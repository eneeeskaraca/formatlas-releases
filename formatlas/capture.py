"""Windows screen capture with graceful MP4 finalization."""

from __future__ import annotations

import os
import re
import subprocess
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Callable

from .converter import _publish
from .i18n import tr
from .media import MediaError, media_tool, probe

_HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
CAPTURE_RATES = (15, 24, 30, 60)


def microphone_names() -> list[str]:
    if os.name != "nt":
        return []
    command = [str(media_tool("ffmpeg")), "-hide_banner", "-list_devices", "true", "-f", "dshow", "-i", "dummy"]
    try:
        result = subprocess.run(command, capture_output=True, stdin=subprocess.DEVNULL, timeout=5, creationflags=_HIDDEN)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise MediaError(tr("Mikrofon listesi alınamadı.")) from error
    text = result.stderr.decode("utf-8", errors="replace")
    return list(dict.fromkeys(re.findall(r'^\[dshow @ [^\]]+\] +"([^"\r\n]+)" \(audio\)\s*$', text, re.MULTILINE)))


def _desktop_input(rate: int, show_cursor: bool) -> list[str]:
    if os.name != "nt":
        raise MediaError(tr("Ekran kaydı bu sürümde Windows üzerinde çalışır."))
    return ["-f", "gdigrab", "-framerate", str(rate), "-draw_mouse", str(int(show_cursor)), "-i", "desktop"]


def record_screen(
    destination: Path, rate: int, show_cursor: bool, microphone: str | None,
    *, stop: Callable[[], bool], started: Callable[[], None] = lambda: None,
) -> Path:
    if rate not in CAPTURE_RATES:
        raise MediaError(tr("Geçersiz kare hızı."))
    video = _desktop_input(rate, show_cursor)
    ffmpeg = media_tool("ffmpeg")
    ffprobe = media_tool("ffprobe")
    if stop():
        raise MediaError(tr("Kayıt başlamadan durduruldu."))
    destination = destination.expanduser().resolve()
    destination.mkdir(parents=True, exist_ok=True)
    stem = tr("Ekran kaydı {timestamp}", timestamp=f"{datetime.now():%Y-%m-%d %H-%M-%S}")
    with tempfile.TemporaryDirectory(dir=destination, prefix=".formatlas-screen-") as folder:
        staging = Path(folder) / "recording.mp4"
        audio = []
        mapping = ["-map", "0:v:0"]
        if microphone:
            audio = ["-f", "dshow", "-i", f"audio={microphone}"]
            mapping += ["-map", "1:a:0", "-af", "aresample=async=1", "-c:a", "aac", "-b:a", "160k"]
        command = [
            str(ffmpeg), "-hide_banner", "-loglevel", "warning", "-n",
            *video, *audio, *mapping, "-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2",
            "-c:v", "libx264", "-preset", "ultrafast", "-crf", "19", "-pix_fmt", "yuv420p",
            "-movflags", "+faststart", str(staging),
        ]
        with tempfile.TemporaryFile(dir=folder) as errors, subprocess.Popen(
            command, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=errors,
            creationflags=_HIDDEN,
        ) as process:
            try:
                started()
                while process.poll() is None:
                    if stop():
                        try:
                            process.stdin.write(b"q\n")
                            process.stdin.flush()
                        except BrokenPipeError:
                            pass
                        try:
                            process.wait(timeout=25)
                        except subprocess.TimeoutExpired as error:
                            raise MediaError(tr("FFmpeg ekran kaydını zamanında tamamlamadı.")) from error
                        break
                    try:
                        process.wait(timeout=0.18)
                    except subprocess.TimeoutExpired:
                        pass
                if process.returncode != 0:
                    errors.seek(max(0, errors.seek(0, os.SEEK_END) - 4096))
                    details = errors.read().decode("utf-8", errors="replace").strip()
                    if details:
                        raise MediaError(tr("Ekran kaydı tamamlanamadı.\n{details}", details=details[-900:]))
                    raise MediaError(tr("Ekran kaydı tamamlanamadı."))
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()
        if not staging.is_file() or not probe(staging, ffprobe).video_size:
            raise MediaError(tr("Kaydedilebilir görüntü oluşmadı."))
        return _publish(staging, destination, stem, ".mp4")
