"""Media stream selection, extraction names, and subtitle compatibility."""

import re
from dataclasses import dataclass

from .i18n import N_, tr


TRACK_LABELS = {"video": N_("Görüntü"), "audio": N_("Ses"), "subtitle": N_("Altyazı")}
_TRACK_NAMES = {"video": "video", "audio": "ses", "subtitle": "altyazi"}
_TRACK_SPECIFIERS = {"video": "v", "audio": "a", "subtitle": "s"}
MULTI_AUDIO_FORMATS = frozenset({"mp4", "mkv", "mov", "webm", "avi", "wmv", "ts", "m2ts", "mts", "mka"})
AUDIO_SELECTION_OPERATIONS = frozenset({"convert", "trim", "fasttrim", "split", "crop", "delogo", "blur", "watermark", "subtitles"})
SUBTITLE_RETENTION_OPERATIONS = frozenset({"convert", "fasttrim", "crop", "delogo", "blur", "watermark"})
SUBTITLE_OUTPUTS = {"mp4": "mov_text", "mov": "mov_text", "webm": "webvtt", "mkv": "copy"}
TEXT_SUBTITLE_CODECS = frozenset({"ass", "ssa", "subrip", "text", "mov_text", "webvtt", "microdvd", "sami", "jacosub", "mpl2",
                                 "pjs", "realtext", "subviewer", "subviewer1", "vplayer", "stl", "ttml"})
_NATIVE_SUBTITLES = {"ass": "ass", "ssa": "ass", "subrip": "srt", "webvtt": "vtt", "hdmv_pgs_subtitle": "sup"}


@dataclass(frozen=True)
class MediaTrack:
    index: int
    kind: str
    ordinal: int
    codec: str
    language: str = ""
    title: str = ""

    @property
    def description(self) -> str:
        return " · ".join(part for part in (
            f"{tr(TRACK_LABELS[self.kind])} {self.ordinal}", self.codec.upper(), self.language, self.title,
        ) if part)

    def extraction_spec(self) -> tuple[str, list[str]]:
        if self.kind == "audio":
            return "mka", ["-c", "copy"]
        if self.kind == "video":
            return "mkv", ["-c", "copy"]
        if suffix := _NATIVE_SUBTITLES.get(self.codec):
            return suffix, ["-c", "copy"]
        if self.codec in TEXT_SUBTITLE_CODECS:
            return "srt", ["-c:s", "srt"]
        return "mks", ["-c", "copy", "-f", "matroska"]

    @property
    def file_stem(self) -> str:
        language = f"-{self.language.lower()}" if re.fullmatch(r"[a-zA-Z]{2,8}(?:-[a-zA-Z0-9]{2,6})?", self.language) else ""
        return f"{_TRACK_NAMES[self.kind]}-{self.ordinal:02d}{language}"

    def metadata_args(self, output_index: int, fmt: str) -> list[str]:
        flag = f"-metadata:s:{_TRACK_SPECIFIERS[self.kind]}:{output_index}"
        args = []
        if self.language:
            args.extend((flag, f"language={self.language}"))
        if self.title:
            field = "handler_name" if fmt in ("mp4", "mov") else "title"
            args.extend((flag, f"{field}={self.title}"))
        return args


def media_tracks(streams: list[dict]) -> tuple[MediaTrack, ...]:
    ordinals = dict.fromkeys(TRACK_LABELS, 0)
    result = []
    for stream in streams:
        kind = stream.get("codec_type")
        if kind not in ordinals or stream.get("disposition", {}).get("attached_pic"):
            continue
        ordinals[kind] += 1
        tags = {key.lower(): value for key, value in stream.get("tags", {}).items()}
        handler = tags.get("handler_name", "")
        default_handlers = ("videohandler", "soundhandler", "subtitlehandler")
        title = tags.get("title") or (handler if handler.lower() not in default_handlers else "")
        result.append(MediaTrack(stream["index"], kind, ordinals[kind], stream.get("codec_name", ""),
                                 tags.get("language", ""), title))
    return tuple(result)


@dataclass(frozen=True)
class TrackOptions:
    audio_number: int | None = None
    all_audio: bool = False
    keep_subtitles: bool = False
    extract_kinds: tuple[str, ...] = tuple(TRACK_LABELS)
    extract_indices: tuple[int, ...] = ()
    mux_keep_source_audio: bool = False

    def __post_init__(self):
        if self.audio_number is not None and (not 1 <= self.audio_number <= 999 or self.all_audio):
            raise ValueError(tr("Tek bir ses parçası veya tüm ses parçalarını seçin."))
        if any(kind not in TRACK_LABELS for kind in self.extract_kinds) or any(index < 0 for index in self.extract_indices):
            raise ValueError(tr("Geçerli kanalları seçin."))

    def audio_map(self, input_index: int = 0) -> str:
        prefix = f"{input_index}:a"
        return prefix if self.all_audio else f"{prefix}:{(self.audio_number or 1) - 1}"
