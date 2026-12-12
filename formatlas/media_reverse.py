"""Reverse decoded media in disk-backed pieces before final encoding."""

from __future__ import annotations

import csv
import json
import subprocess
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import TYPE_CHECKING, Callable

from .i18n import tr

if TYPE_CHECKING:
    from .media import MediaInfo


_VIDEO_BUFFER = 256 * 1024 ** 2
_AUDIO_BLOCK = 8 * 1024 ** 2
_SMALL_VIDEO_FORMATS = frozenset({"yuv420p", "yuvj420p", "nv12", "nv21", "gray"})
_NUT_INPUT = ("-protocol_whitelist", "file", "-format_whitelist", "nut", "-f", "nut")
_HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class ReverseError(Exception):
    """A stream could not be prepared for reverse playback."""


class ReverseCancelled(ReverseError):
    """Reverse processing was cancelled between subprocesses or audio blocks."""


@dataclass(frozen=True)
class ReversedInput:
    args: list[str]
    duration: float
    audio_index: int
    video_duration: float = 0
    final_hold: float | None = None


def _check_cancel(cancelled: Callable[[], bool]) -> None:
    if cancelled():
        raise ReverseCancelled(tr("İşlem durduruldu."))


def _reversed_pts(ffprobe: Path, part: Path, duration: Fraction) -> tuple[str, str, float | None]:
    """Return a filter that mirrors variable frame intervals as well as frame order."""
    try:
        result = subprocess.run([
            str(ffprobe), "-v", "error", *_NUT_INPUT, "-select_streams", "v:0", "-show_packets",
            "-show_entries", "packet=pts,duration:stream=time_base", "-of", "json", str(part),
        ], capture_output=True, check=True, timeout=30, creationflags=_HIDDEN)
        data = json.loads(result.stdout)
        time_base = Fraction(data["streams"][0]["time_base"])
        points = [int(packet["pts"]) for packet in data["packets"]]
        elapsed = [point - points[0] for point in points]
        end = max(round(duration / time_base), elapsed[-1] + 1)
        nominal = int(data["packets"][0].get("duration") or 0)
    except (OSError, ValueError, KeyError, IndexError, ZeroDivisionError, subprocess.SubprocessError) as error:
        raise ReverseError(tr("Geçici video parçasının zaman bilgisi okunamadı.")) from error

    def expression(low: int, high: int) -> str:
        if high - low == 1:
            return str(end - times[low])
        middle = (low + high) // 2
        return f"if(lt(N,{middle}),{expression(low, middle)},{expression(middle, high)})"

    # The reverse filter leaves the original PTS order in place. Mirror each frame's end time.
    times = [end, *reversed(elapsed[1:])]
    first_hold = times[-1]
    final_hold = float(first_hold * time_base) if abs(first_hold - nominal) > 1 else None
    return f"reverse,settb={time_base},setpts='{expression(0, len(times))}'", str(time_base), final_hold


def _reverse_video(
    source_args: list[str], info: MediaInfo, duration: float, folder: Path, ffprobe: Path,
    run: Callable[..., None], progress: Callable[[float], None], cancelled: Callable[[], bool],
) -> tuple[list[str], float, float | None]:
    width, height = info.video_size
    bytes_per_pixel = 2 if info.pixel_format in _SMALL_VIDEO_FORMATS else 8
    frames = max(1, min(240, _VIDEO_BUFFER // (width * height * bytes_per_pixel)))
    manifest = folder / "video.csv"
    args = [*source_args, "-map", "0:V:0", "-an", "-c:v", "ffv1", "-threads", "2", "-g", str(frames),
            "-fps_mode", "passthrough", "-enc_time_base", "demux", "-f", "segment", "-segment_time", "0",
            "-reset_timestamps", "1", "-segment_list", manifest.name]
    run(args, manifest, duration, lambda part: progress(part * 0.5), render_to="part-%06d.nut")

    script = folder / "reversed.ffconcat"
    reverse_entries = []
    segments = []
    with manifest.open(encoding="ascii", newline="") as source:
        for index, row in enumerate(csv.reader(source)):
            if len(row) != 3 or row[0] != f"part-{index:06d}.nut":
                raise ReverseError(tr("Geçici video parça listesi okunamadı."))
            try:
                segments.append((Fraction(row[1]), Fraction(row[2])))
            except (ValueError, ZeroDivisionError) as error:
                raise ReverseError(tr("Geçici video parçasının süresi okunamadı.")) from error
    if not segments:
        raise ReverseError(tr("Ters çevrilebilecek video karesi bulunamadı."))
    # The next segment's first timestamp includes any hold between variable-rate frames.
    boundaries = [start for start, _ in segments] + [segments[-1][1]]
    lengths = [end - start for start, end in zip(boundaries, boundaries[1:])]
    if any(length <= 0 for length in lengths):
        raise ReverseError(tr("Geçici video parçasının süresi okunamadı."))

    final_hold = None
    for index, length in enumerate(lengths):
        _check_cancel(cancelled)
        part = folder / f"part-{index:06d}.nut"
        output = folder / f"reverse-{index:06d}.nut"
        filter_chain, time_base, hold = _reversed_pts(ffprobe, part, length)
        if index == 0:
            final_hold = hold
        args = [*_NUT_INPUT, "-i", str(part), "-map", "0:V:0", "-vf", filter_chain,
                "-c:v", "ffv1", "-threads", "2", "-fps_mode", "passthrough", "-enc_time_base", time_base]
        run(args, output, float(length), lambda part: progress(0.5 + 0.5 * (index + part) / len(lengths)))
        part.unlink()
        reverse_entries.append(f"file {output.name}\nduration {float(length):.6f}\n")
        progress(0.5 + 0.5 * (index + 1) / len(lengths))

    script.write_text("ffconcat version 1.0\n" + "".join(reversed(reverse_entries)), encoding="ascii")
    args = ["-protocol_whitelist", "file", "-format_whitelist", "concat,nut", "-f", "concat", "-safe", "1", "-i", str(script)]
    return args, float(sum(lengths)), final_hold


def _reverse_audio(
    source_args: list[str], info: MediaInfo, duration: float, folder: Path, run: Callable[..., None],
    progress: Callable[[float], None], cancelled: Callable[[], bool], *, paired: bool,
) -> tuple[list[str], float]:
    if not (info.sample_rate and info.audio_channels):
        raise ReverseError(tr("Ters çevirme için ses kanalı sayısı ve örnekleme hızı okunabilmeli."))
    source = folder / "decoded.f64"
    output = folder / "reversed.f64"
    args = [*source_args, "-map", "0:a:0", "-vn", "-c:a", "pcm_f64le", "-f", "f64le"]
    if paired and duration:
        args.extend(("-af", f"aresample=async=1:first_pts=0,apad=whole_dur={duration:.9g},atrim=duration={duration:.9g}"))
    run(args, source, duration, lambda part: progress(part * 0.5))
    frame_size = 8 * info.audio_channels
    block_size = max(1, _AUDIO_BLOCK // frame_size) * frame_size
    size = left = source.stat().st_size
    if not size or size % frame_size:
        raise ReverseError(tr("Ters çevrilebilecek ses örneği bulunamadı."))
    with source.open("rb") as decoded, output.open("xb") as target:
        while left:
            _check_cancel(cancelled)
            count = min(block_size, left)
            left -= count
            decoded.seek(left)
            data = decoded.read(count)
            if len(data) != count:
                raise ReverseError(tr("Geçici ses dosyasının tamamı okunamadı."))
            # Keep channels together by reversing complete interleaved sample frames.
            block = bytearray(count)
            for offset in range(frame_size):
                block[offset::frame_size] = data[offset::frame_size][::-1]
            target.write(block)
            progress(0.5 + 0.5 * (size - left) / size)
    source.unlink()
    args = ["-protocol_whitelist", "file", "-format_whitelist", "f64le", "-f", "f64le",
            "-ar", str(info.sample_rate), "-ac", str(info.audio_channels)]
    if info.audio_layout:
        args.extend(("-ch_layout", info.audio_layout))
    return [*args, "-i", str(output)], size / (frame_size * info.sample_rate)


def prepare_reverse(
    source_args: list[str], info: MediaInfo, duration: float, folder: Path, ffprobe: Path, run: Callable[..., None],
    progress: Callable[[float], None], cancelled: Callable[[], bool], *, video: bool, audio: bool,
) -> ReversedInput:
    """Prepare only the streams used by the destination, using lossless intermediates."""
    folder.mkdir()
    args = []
    video_length = audio_length = 0.0
    final_hold = None
    half = 0.5 if video and audio else 1.0
    if video:
        args, video_length, final_hold = _reverse_video(source_args, info, duration, folder, ffprobe, run,
                                                        lambda part: progress(part * half), cancelled)
    if audio:
        audio_args, audio_length = _reverse_audio(source_args, info, max(duration, video_length), folder, run,
                                                  lambda part: progress(1 - half + part * half), cancelled, paired=video)
        args.extend(audio_args)
    return ReversedInput(args, max(video_length, audio_length), int(video and audio), video_length, final_hold)
