"""Reusable output format and encoding settings for media jobs."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass

from .i18n import N_, tr
from .media import COPY_AUDIO_FORMATS, MediaError, media_formats, validate_profile_name
from .media_encoding import (
    AUDIO_CODEC_LABELS, AUDIO_FORMATS, CODEC_LABELS, DEVICE_PROFILES, FRAME_MODES, QUALITY_OPTIONS, SAMPLE_FORMAT_LABELS, VIDEO_FORMATS,
    EncodingOptions,
)
from .media_hls import HLS_FORMAT, HLS_SEGMENT_SECONDS


@dataclass(frozen=True)
class OutputProfile:
    name: str
    format: str
    encoding: EncodingOptions
    hls_segment: float = HLS_SEGMENT_SECONDS

    def __post_init__(self):
        validate_profile_name(self.name)
        if self.format not in VIDEO_FORMATS and self.format not in AUDIO_FORMATS and self.format not in COPY_AUDIO_FORMATS:
            raise MediaError(tr("Geçersiz çıktı biçimi."))
        if not 0.1 <= self.hls_segment <= 3600:
            raise MediaError(tr("M3U8 parça süresi 0,1 ile 3600 saniye arasında olmalı."))

    def supports(self, operation: str, formats: tuple[str, ...]) -> bool:
        if self.format not in formats:
            return False
        try:
            self.encoding.validate(self.format, operation)
        except ValueError:
            return False
        return True

    @property
    def details(self) -> str:
        items = [self.format.upper()]
        encoding = self.encoding
        if encoding.profile:
            items.append(tr(DEVICE_PROFILES[encoding.profile][0]))
        if encoding.codec:
            items.append(tr(CODEC_LABELS[encoding.codec]))
        if encoding.audio_codec:
            items.append(tr(AUDIO_CODEC_LABELS[encoding.audio_codec]))
        if encoding.size:
            items.append(" × ".join(map(str, encoding.size)) + " px")
        if encoding.frame_mode != "fit":
            items.append(tr(FRAME_MODES.get(encoding.frame_mode, N_("Geçersiz yerleşim"))))
        if encoding.quality:
            items.append(tr(QUALITY_OPTIONS[encoding.quality]))
        if encoding.frame_rate:
            items.append(f"{encoding.frame_rate:g} FPS")
        if encoding.sample_rate:
            items.append(f"{encoding.sample_rate:g} Hz")
        if encoding.sample_format:
            items.append(tr(SAMPLE_FORMAT_LABELS[encoding.sample_format]))
        if encoding.limit_mib:
            items.append(f"≤ {encoding.limit_mib:g} MiB")
        if encoding.limit_percent:
            items.append(tr("Kaynağın en çok %{percent}’i", percent=encoding.limit_percent))
        if self.format == HLS_FORMAT:
            items.append(tr("{seconds:g} sn/parça", seconds=self.hls_segment))
        return " · ".join(items)


def load_profiles(value: str) -> list[OutputProfile]:
    try:
        records = json.loads(value)
    except (TypeError, ValueError):
        return []
    if not isinstance(records, list):
        return []
    result = []
    names = set()
    for entry in records:
        try:
            name, fmt = entry["name"], entry["format"]
            data = dict(entry["encoding"])
            if data.get("size") is not None:
                data["size"] = tuple(data["size"])
            encoding = EncodingOptions(**data)
            profile = OutputProfile(name, fmt, encoding, entry.get("hls_segment", HLS_SEGMENT_SECONDS))
            if not any(profile.supports(operation, media_formats(operation)) for operation in ("convert", "recover")):
                continue
        except (KeyError, AttributeError, TypeError, ValueError, MediaError):
            continue
        if name.casefold() not in names:
            result.append(profile)
            names.add(name.casefold())
    return result


def save_profiles(profiles: list[OutputProfile]) -> str:
    return json.dumps([asdict(profile) for profile in profiles], ensure_ascii=False)
