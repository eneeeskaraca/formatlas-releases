"""Download one online video to a local file."""

from __future__ import annotations

import re
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable
from urllib.parse import urlsplit

from yt_dlp import YoutubeDL
from yt_dlp.globals import plugin_dirs
from yt_dlp.utils import DownloadError as ExtractorError, sanitize_filename

from .converter import _publish
from .i18n import tr
from .media import MediaCancelled, MediaError, MediaOptions, media_tool, probe, process_media

VIDEO_HEIGHTS = (None, 1080, 720, 480)
_DEVICE_NAMES = re.compile(r"(?:con|prn|aux|nul|conin\$|conout\$|com[0-9¹²³]|lpt[0-9¹²³])", re.IGNORECASE)
_LINK = re.compile(r'https?://[^\s"<>\']+')


class DownloadError(Exception):
    """The URL or its downloaded media could not be processed."""


class DownloadStopped(DownloadError):
    """The user interrupted the download."""


@dataclass(frozen=True)
class DownloadOptions:
    url: str
    destination: Path
    audio_only: bool = False
    max_height: int | None = None

    def __post_init__(self):
        url = self.url.strip()
        try:
            parts = urlsplit(url)
            parts.port  # Reject malformed explicit ports.
        except ValueError as error:
            raise DownloadError(tr("Geçerli bir web bağlantısı girin.")) from error
        if (parts.scheme not in ("http", "https") or not parts.hostname or parts.username is not None
                or any(character.isspace() or ord(character) < 32 for character in url)):
            raise DownloadError(tr("Geçerli bir HTTP veya HTTPS bağlantısı girin."))
        if self.max_height not in VIDEO_HEIGHTS:
            raise DownloadError(tr("Geçersiz video çözünürlüğü."))
        object.__setattr__(self, "url", url)


class _QuietLogger:
    def debug(self, _message):
        pass

    warning = error = debug


class _SingleVideoDownload(YoutubeDL):
    def __init__(self, settings: dict, stage: Path):
        self.stage = stage
        super().__init__(settings)

    def get_output_path(self, dir_type='', filename=None):
        # Apply the literal destination after yt-dlp expands the filename template.
        return str(self.stage / super().get_output_path(dir_type, filename))

    def process_ie_result(self, ie_result, download=True, extra_info=None):
        if ie_result.get("_type") in ("playlist", "multi_video"):
            raise DownloadError(tr("Bir video bağlantısı girin. Oynatma listeleri tek seferde indirilmez."))
        if ie_result.get("live_status") in ("is_live", "is_upcoming"):
            raise DownloadError(tr("Tamamlanmış bir video seçin."))
        return super().process_ie_result(ie_result, download, extra_info)


def _output_stem(title: str) -> str:
    stem = sanitize_filename(title).strip(" .")[:110].rstrip(" .") or "Video"
    if _DEVICE_NAMES.fullmatch(stem.partition(".")[0].rstrip()):
        return f"_{stem}"
    return stem


def _video_selector(height: int | None) -> str:
    cap = f"[height<=?{height}]" if height else ""
    return f"bv*{cap}+ba/b{cap}/bv{cap}"


def download_video(
    options: DownloadOptions,
    *,
    progress: Callable[[int], None] = lambda _: None,
    status: Callable[[str], None] = lambda _: None,
    cancelled: Callable[[], bool] = lambda: False,
) -> Path:
    def check_cancelled() -> None:
        if cancelled():
            raise DownloadStopped(tr("İndirme durduruldu."))

    check_cancelled()
    root = options.destination.expanduser().resolve()
    ffmpeg, ffprobe = media_tool("ffmpeg"), media_tool("ffprobe")
    runtimes = {name: {"path": path} for name in ("deno", "node") if (path := shutil.which(name))}
    root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root, prefix=".formatlas-download-") as folder:
        stage = Path(folder)
        completed = []

        def observe(event: dict) -> None:
            check_cancelled()
            if event.get("status") == "downloading":
                received = event.get("downloaded_bytes") or 0
                total = event.get("total_bytes") or event.get("total_bytes_estimate") or 0
                progress(min(98, int(received * 100 / total)) if total > 0 else -1)
                status(tr("İndiriliyor…"))

        def postprocess(event: dict) -> None:
            check_cancelled()
            if event.get("status") == "started":
                progress(-1)
                status(tr("Dosya hazırlanıyor…"))

        plugin_dirs.value = []  # Use the extractors included with the application.
        settings = {
            "cachedir": False,
            "logger": _QuietLogger(),
            "quiet": True,
            "noprogress": True,
            "noplaylist": True,
            "retries": 1,
            "fragment_retries": 1,
            "extractor_retries": 1,
            "socket_timeout": 8,
            "progress_delta": 0.2,
            "windowsfilenames": True,
            "outtmpl": {"default": "source.%(ext)s"},
            "format": "bestaudio/best" if options.audio_only else _video_selector(options.max_height),
            "merge_output_format": "mp4/mkv",
            "ffmpeg_location": str(ffmpeg.parent),
            "js_runtimes": runtimes,
            "remote_components": [],
            "progress_hooks": [observe],
            "postprocessor_hooks": [postprocess],
            "post_hooks": [completed.append],
        }
        try:
            with _SingleVideoDownload(settings, stage) as downloader:
                details = downloader.extract_info(options.url, download=True)
        except ExtractorError as error:
            check_cancelled()
            detail = _LINK.sub(tr("[bağlantı]"), str(error)).removeprefix("ERROR: ").strip()[:490]
            raise DownloadError(tr("Video indirilemedi. {detail}", detail=detail)) from error

        check_cancelled()
        if not details or len(completed) != 1:
            raise DownloadError(tr("Bağlantıda indirilebilir tek bir video bulunamadı."))
        source = Path(completed[0])
        suffix = source.suffix.lower()
        if (source.parent.resolve() != stage or source.is_symlink() or not source.is_file()
                or not re.fullmatch(r"\.[a-z0-9]{1,10}", suffix)):
            raise DownloadError(tr("İndirilen video dosyası bulunamadı."))
        media = probe(source, ffprobe)
        if options.audio_only:
            status(tr("MP3 hazırlanıyor…"))
            try:
                source, = process_media(
                    [source], MediaOptions("convert", "mp3", stage),
                    progress=lambda value: progress(min(99, int(value * 100))), cancelled=cancelled,
                )
            except MediaCancelled as error:
                raise DownloadStopped(tr("İndirme durduruldu.")) from error
            suffix = ".mp3"
        elif not media.video_size:
            raise DownloadError(tr("Bağlantıda video kanalı bulunamadı. Ses için MP3 çıktısını seçin."))
        elif options.max_height is not None and media.video_size[1] > options.max_height:
            raise DownloadError(tr("Kaynak video seçilen çözünürlükten büyük. En yüksek kalite seçeneğini kullanın."))

        check_cancelled()
        result = _publish(source, root, _output_stem(str(details.get("title") or "Video")), suffix)
    progress(100)
    return result
