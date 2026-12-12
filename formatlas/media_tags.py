"""Descriptive media tags and artwork found by FFprobe."""

from dataclasses import dataclass
from pathlib import Path

from .converter import SUPPORTED_EXTENSIONS
from .i18n import N_, tr


EDITABLE_TAGS = {
    "title": N_("Başlık"),
    "artist": N_("Sanatçı"),
    "album": N_("Albüm"),
    "album_artist": N_("Albüm sanatçısı"),
    "composer": N_("Besteci"),
    "date": N_("Tarih"),
    "genre": N_("Tür"),
    "track": N_("Parça numarası"),
    "comment": N_("Açıklama"),
}
TAG_FORMATS = frozenset({"mp3", "m4a", "flac", "mp4", "mkv", "mka", "mov"})
MATROSKA_FORMATS = frozenset({"mkv", "mka"})
COVER_FORMATS = TAG_FORMATS | {"ogg", "opus"}
_CODEC_EXTENSIONS = {"mjpeg": "jpg", "png": "png", "webp": "webp", "bmp": "bmp", "gif": "gif", "tiff": "tif"}
_MIME_EXTENSIONS = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp", "image/bmp": "bmp",
                    "image/gif": "gif", "image/tiff": "tif"}


@dataclass(frozen=True)
class MediaTagOptions:
    fields: tuple[tuple[str, str], ...] = ()
    clear_tags: bool = False
    cover: Path | None = None
    remove_cover: bool = False

    def __post_init__(self):
        keys = [key for key, _ in self.fields]
        if len(set(keys)) != len(keys) or any(key not in EDITABLE_TAGS or "\0" in value for key, value in self.fields):
            raise ValueError(tr("Her etiket için bir geçerli değer girin."))
        if self.cover is not None:
            if self.remove_cover:
                raise ValueError(tr("Kapak eklemek veya kapağı kaldırmak için bir seçenek belirleyin."))
            if self.cover.suffix.lower() not in SUPPORTED_EXTENSIONS or not self.cover.is_file():
                raise ValueError(tr("Kapak için desteklenen bir görsel dosyası seçin."))


@dataclass(frozen=True)
class EmbeddedCover:
    index: int
    suffix: str
    mime: str
    attachment: bool
    needs_encoding: bool = False


def embedded_covers(streams: list[dict]) -> list[EmbeddedCover]:
    covers = []
    for stream in streams:
        tags = {key.lower(): value for key, value in stream.get("tags", {}).items()}
        attachment = stream.get("codec_type") == "attachment"
        mime = tags.get("mimetype", "").lower()
        if attachment and mime in _MIME_EXTENSIONS:
            covers.append(EmbeddedCover(stream["index"], _MIME_EXTENSIONS[mime], mime, True))
        elif stream.get("disposition", {}).get("attached_pic"):
            original = _CODEC_EXTENSIONS.get(stream.get("codec_name"))
            extension = original or "png"
            mime = next(kind for kind, suffix in _MIME_EXTENSIONS.items() if suffix == extension)
            covers.append(EmbeddedCover(stream["index"], extension, mime, False, original is None))
    return covers
