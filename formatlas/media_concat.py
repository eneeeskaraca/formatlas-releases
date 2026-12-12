"""Validate local inputs and write the FFmpeg stream-copy join manifest."""

from pathlib import Path

from .i18n import tr


_STREAM_FIELDS = (
    "codec_type", "codec_name", "profile", "time_base", "extradata_hash", "width", "height", "pix_fmt",
    "sample_aspect_ratio", "color_range", "color_space", "color_transfer", "color_primaries",
    "sample_rate", "sample_fmt", "channels", "channel_layout", "bits_per_raw_sample",
)


def _join_signature(details: dict) -> tuple:
    streams = []
    for stream in details.get("streams", []):
        rotation = next((item.get("rotation") for item in stream.get("side_data_list", []) if "rotation" in item), 0)
        streams.append((*[stream.get(field) for field in _STREAM_FIELDS], rotation,
                        bool(stream.get("disposition", {}).get("attached_pic"))))
    return tuple(streams)


def write_join_manifest(paths: list[Path], inspections: list[dict], destination: Path) -> None:
    expected = _join_signature(inspections[0])
    lines = ["ffconcat version 1.0"]
    for path, details in zip(paths, inspections):
        if _join_signature(details) != expected:
            raise ValueError(tr("{name} ilk dosyayla aynı akış biçimine sahip değil. Bu dosyaları standart modda birleştirin.", name=path.name))
        location = path.as_posix()
        if "\n" in location or "\r" in location:
            raise ValueError(tr("Dosya adında satır sonu varken yeniden kodlamadan birleştirilemez."))
        escaped = location.replace("'", "'\\''")
        lines.append(f"file '{escaped}'")
    destination.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
