"""Convert readable video discs and Audio CD tracks to local media files."""

from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
import wave
from dataclasses import dataclass
from pathlib import Path
from threading import Event, Thread
from time import monotonic
from typing import Callable

from .converter import _publish, _publish_directory
from .i18n import N_, tr
from .media import (
    AUDIO_FORMATS, VIDEO_FORMATS, MediaCancelled, MediaError, MediaOptions, _encode_args, _run,
    media_tool, probe, process_media,
)
from .media_hls import HLS_FORMAT, HLS_SEGMENT_SECONDS, hls_output_args

DISC_TYPES = {"dvd": N_("Video DVD"), "bluray": N_("Blu-ray"), "cd": N_("Müzik CD’si")}
_SECTOR_BYTES = 2352
_HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_CUE_FILE = re.compile(r'FILE\s+(?:"([^"]+)"|(\S+))\s+BINARY', re.IGNORECASE)
_CUE_TRACK = re.compile(r"TRACK\s+(\d{1,2})\s+(\S+)", re.IGNORECASE)
_CUE_INDEX = re.compile(r"INDEX\s+01\s+(\d+):([0-5]\d):([0-7]\d)", re.IGNORECASE)


@dataclass(frozen=True)
class DiscOptions:
    source: Path
    kind: str
    output_format: str
    destination: Path
    selection: int = 0

    def __post_init__(self):
        if self.kind not in DISC_TYPES:
            raise MediaError(tr("Bir disk türü seçin."))
        if self.output_format not in (AUDIO_FORMATS if self.kind == "cd" else VIDEO_FORMATS):
            raise MediaError(tr("Disk türüne uygun bir çıktı biçimi seçin."))
        minimum, maximum = (-1, 99999) if self.kind == "bluray" else (0, 99)
        if not minimum <= self.selection <= maximum:
            raise MediaError(tr("Seçilen başlık veya parça numarası geçersiz."))


@dataclass(frozen=True)
class _Track:
    number: int
    start: int
    end: int
    image: Path


def optical_drives() -> list[str]:
    if os.name != "nt":
        return []
    import ctypes

    get_type = ctypes.windll.kernel32.GetDriveTypeW
    get_type.argtypes = (ctypes.c_wchar_p,)
    get_type.restype = ctypes.c_uint
    return [f"{letter}:\\" for letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ" if get_type(f"{letter}:\\") == 5]


def _cue_tracks(path: Path) -> list[_Track]:
    if path.stat().st_size > 256_000:
        raise MediaError(tr("CUE dosyası okunamayacak kadar büyük."))
    try:
        text = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        text = path.read_text(encoding="cp1254", errors="replace")
    entries = []
    files = {}
    image = None
    pending = None
    numbers = set()
    for raw in text.splitlines():
        line = raw.strip()
        if pending is not None and line.upper().startswith(("FILE ", "TRACK ")):
            raise MediaError(tr("CUE parçasının INDEX 01 konumu eksik."))
        if match := _CUE_FILE.fullmatch(line):
            name = match.group(1) or match.group(2)
            image = (path.parent / name).resolve()
            if (image.parent != path.parent or image == path or not image.is_file()
                    or image.suffix.lower() not in (".bin", ".img", ".raw")):
                raise MediaError(tr("CUE dosyasının yanındaki BIN veya IMG imajı bulunamadı."))
            size = image.stat().st_size
            if size % _SECTOR_BYTES:
                raise MediaError(tr("CD imajında eksik veya geçersiz sektör var."))
            files[image] = size // _SECTOR_BYTES
            pending = None
        elif line.upper().startswith("FILE "):
            raise MediaError(tr("CUE içinde bir BINARY disk imajı seçin."))
        elif match := _CUE_TRACK.fullmatch(line):
            number = int(match.group(1))
            if not image or not 1 <= number <= 99 or number in numbers:
                raise MediaError(tr("CUE parça numaraları geçersiz."))
            numbers.add(number)
            pending = (number, match.group(2).upper() == "AUDIO")
        elif match := _CUE_INDEX.fullmatch(line):
            minute, second, frame = map(int, match.groups())
            if pending is None or frame >= 75:
                raise MediaError(tr("CUE parça konumu geçersiz."))
            entries.append((*pending, (minute * 60 + second) * 75 + frame, image))
            pending = None
    if pending is not None:
        raise MediaError(tr("CUE parçasının INDEX 01 konumu eksik."))

    tracks = []
    for index, (number, audio, start, image) in enumerate(entries):
        following = entries[index + 1] if index + 1 < len(entries) else None
        end = following[2] if following and following[3] == image else files[image]
        if not 0 <= start < end <= files[image]:
            raise MediaError(tr("CUE parça sınırları disk imajıyla uyuşmuyor."))
        if audio:
            tracks.append(_Track(number, start, end, image))
    if not tracks:
        raise MediaError(tr("CUE dosyasında bir müzik parçası bulunamadı."))
    return tracks


def _read_drive(
    drive: str, stage: Path, check_cancelled: Callable[[], None],
) -> list[_Track]:
    ffprobe = media_tool("ffprobe")
    input_args = ["-probesize", "2352", "-analyzeduration", "1", "-f", "libcdio", "-i", drive]
    try:
        data = subprocess.run(
            [str(ffprobe), "-v", "error", *input_args, "-show_chapters", "-of", "json"],
            capture_output=True, check=True, timeout=25, creationflags=_HIDDEN,
        )
        chapters = json.loads(data.stdout.decode("utf-8", errors="replace"))
        ranges = [(int(ch.get("tags", {}).get("title", "").split()[-1]), int(ch["start"]), int(ch["end"]))
                  for ch in chapters.get("chapters", []) if ch["time_base"] == "1/75"]
    except (subprocess.SubprocessError, ValueError, OSError, KeyError, IndexError) as error:
        raise MediaError(tr("Müzik CD’si okunamadı. Sürücüde okunabilir bir müzik CD’si ve libcdio destekli FFmpeg olmalı.")) from error
    if not ranges or ranges[0][1] < 0 or any(start >= end for _, start, end in ranges):
        raise MediaError(tr("CD’de geçerli parça bilgisi bulunamadı."))
    check_cancelled()
    origin = ranges[0][1]
    remaining = (ranges[-1][2] - origin) * _SECTOR_BYTES
    image = stage / "disc.pcm"
    ready = Event()
    errors = []
    with subprocess.Popen(
        [str(media_tool("ffmpeg")), "-v", "error", "-nostdin", *input_args,
         "-map", "0:a:0", "-c:a", "pcm_s16le", "-flush_packets", "1", "-f", "s16le", "pipe:1"],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, creationflags=_HIDDEN,
    ) as process:
        def copy_pcm():
            try:
                unread = remaining
                with image.open("wb") as output:
                    while unread:
                        data = process.stdout.read(min(unread, _SECTOR_BYTES * 32))
                        if not data:
                            break
                        output.write(data)
                        unread -= len(data)
            except OSError as error:
                errors.append(error)
            finally:
                ready.set()

        reader = Thread(target=copy_pcm, daemon=True)
        reader.start()
        try:
            last_size = 0
            last_read = monotonic()
            while not ready.wait(0.15):
                check_cancelled()
                size = image.stat().st_size if image.exists() else 0
                if size != last_size:
                    last_size = size
                    last_read = monotonic()
                if monotonic() - last_read > 45:
                    raise MediaError(tr("Sürücüden 45 saniyedir ses verisi alınamadı."))
        finally:
            if process.poll() is None:
                process.kill()
            process.wait()
            reader.join()
    if errors or not image.is_file() or image.stat().st_size != remaining:
        raise MediaError(tr("CD’nin bütün ses sektörleri okunamadı."))
    return [_Track(number, start - origin, end - origin, image) for number, start, end in ranges]


def _write_track(track: _Track, path: Path, check_cancelled: Callable[[], None]) -> None:
    with track.image.open("rb") as source, wave.open(str(path), "wb") as output:
        output.setparams((2, 2, 44100, 0, "NONE", "not compressed"))
        source.seek(track.start * _SECTOR_BYTES)
        remaining = (track.end - track.start) * _SECTOR_BYTES
        while remaining:
            check_cancelled()
            data = source.read(min(remaining, _SECTOR_BYTES * 256))
            if not data:
                raise MediaError(tr("Parça {number} eksik veya okunamıyor.", number=track.number))
            output.writeframesraw(data)
            remaining -= len(data)


def rip_disc(
    options: DiscOptions,
    *,
    progress: Callable[[float], None] = lambda _: None,
    cancelled: Callable[[], bool] = lambda: False,
) -> list[Path]:
    def check_cancelled() -> None:
        if cancelled():
            raise MediaCancelled(tr("Disk aktarımı durduruldu."))

    check_cancelled()
    raw = str(options.source)
    source = options.source.expanduser().resolve()
    drive = re.fullmatch(r"[A-Za-z]:[\\/]?", raw) if os.name == "nt" else None
    if drive:
        source = Path(raw[:2] + "\\")
    target = options.destination.expanduser().resolve()
    fmt = options.output_format
    target.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target, prefix=".formatlas-disc-") as directory:
        stage = Path(directory)
        if options.kind == "cd":
            if source.is_file() and source.suffix.lower() == ".cue":
                tracks = _cue_tracks(source)
            elif drive and str(source).upper() in optical_drives():
                progress(-1)
                tracks = _read_drive(source.drive, stage, check_cancelled)
            else:
                raise MediaError(tr("Bir müzik CD’si sürücüsü veya CUE disk imajı seçin."))
            tracks = [track for track in tracks if not options.selection or track.number == options.selection]
            if not tracks:
                raise MediaError(tr("Seçilen parça diskte bulunamadı."))
            staged = []
            for index, track in enumerate(tracks):
                path = stage / (tr("Parça {number:02}", number=track.number) + ".wav")
                _write_track(track, path, check_cancelled)
                if fmt != "wav":
                    output = stage / "encoded"
                    path, = process_media(
                        [path], MediaOptions("convert", fmt, output),
                        progress=lambda value: progress((index + value) / len(tracks)), cancelled=cancelled,
                    )
                staged.append(path)
                progress((index + 1) / len(tracks))
        else:
            if source.is_dir() and source.name.upper() in ("VIDEO_TS", "BDMV"):
                source = source.parent
            if not source.is_dir() and not (source.is_file() and source.suffix.lower() in (".iso", ".img")):
                raise MediaError(tr("Bir disk sürücüsü, disk klasörü veya ISO imajı seçin."))
            if options.kind == "dvd":
                args = ["-protocol_whitelist", "file,crypto", "-f", "dvdvideo", "-title", str(options.selection), "-i", str(source)]
                title = "DVD" if options.selection == 0 else f"DVD {options.selection:02}"
            else:
                args = ["-protocol_whitelist", "file,bluray", "-playlist", str(options.selection), "-i", f"bluray:{source}"]
                title = "Blu-ray" if options.selection < 0 else f"Blu-ray {options.selection:05}"
            path = stage / f"{title}.{fmt}"
            args += _encode_args(fmt)
            if fmt == HLS_FORMAT:
                package = stage / "hls"
                package.mkdir()
                path = package / "index.m3u8"
                args += hls_output_args(package, stage, HLS_SEGMENT_SECONDS)
            progress(-1)
            _run(media_tool("ffmpeg"), args, path, 0, progress, cancelled, workdir=stage)
            if not probe(path).video_size:
                raise MediaError(tr("Diskten oynatılabilir görüntü alınamadı."))
            staged = [path]
        check_cancelled()
        if fmt == HLS_FORMAT:
            result = [_publish_directory(path.parent, target, f"{title}-HLS") / path.name]
        else:
            result = [_publish(path, target, path.stem, path.suffix) for path in staged]
    progress(1)
    return result
