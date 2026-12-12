"""Save validated media queue configurations with their local inputs."""

import math
from dataclasses import asdict, dataclass, is_dataclass, replace
from functools import cache
from pathlib import Path
from types import UnionType
from typing import get_args, get_origin, get_type_hints

from .i18n import tr
from .media import MediaError, MediaOptions
from .media_effects import MusicOptions, SubtitleOptions, WatermarkOptions
from .media_encoding import EncodingOptions
from .media_filters import EditOptions, VideoColorOptions
from .media_pictures import FrameExportOptions, IntroOptions, PictureVideoOptions
from .media_tags import MediaTagOptions
from .media_tracks import TrackOptions
from .queue_plan import QueuePlanError, _path, _portable, _read, _write


@dataclass
class MediaPlan:
    sources: list[Path]
    configurations: list[MediaOptions]
    output_dir: Path | None
    tracks: dict[Path, tuple[int, ...]]


def _json_paths(value, folder: Path):
    if isinstance(value, Path):
        return _portable(value, folder)
    if isinstance(value, dict):
        return {key: _json_paths(item, folder) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_paths(item, folder) for item in value]
    return value


def save_media_plan(destination: Path, plan: MediaPlan):
    destination = destination.expanduser().absolute()
    folder = destination.parent
    configurations = []
    for configuration in plan.configurations:
        settings = asdict(configuration)
        del settings["output_dir"]
        configurations.append(_json_paths(settings, folder))
    _write(destination, {
        "formatlas_queue": 1,
        "kind": "media",
        "files": [_portable(source, folder) for source in plan.sources],
        "options": {
            "output_dir": _portable(plan.output_dir, folder) if plan.output_dir is not None else None,
            "configurations": configurations,
            "tracks": [[_portable(source, folder), list(indices)] for source, indices in plan.tracks.items()],
        },
    })


@cache
def _fields(option_type):
    return get_type_hints(option_type)


def _matches(value, annotation) -> bool:
    if annotation is float:
        return type(value) in (int, float) and math.isfinite(value)
    if annotation is int:
        return type(value) is int and -(2**31) <= value < 2**31
    if annotation in (str, bool):
        return type(value) is annotation
    origin = get_origin(annotation)
    arguments = get_args(annotation)
    if origin is UnionType:
        return any(_matches(value, item) for item in arguments)
    if origin is tuple:
        if not isinstance(value, tuple):
            return False
        if len(arguments) == 2 and arguments[1] is Ellipsis:
            return all(_matches(item, arguments[0]) for item in value)
        return len(value) == len(arguments) and all(_matches(item, kind) for item, kind in zip(value, arguments))
    if not isinstance(value, annotation):
        return False
    return not is_dataclass(value) or all(_matches(getattr(value, name), kind) for name, kind in _fields(annotation).items())


def _configuration(settings: dict, folder: Path, output: Path) -> MediaOptions:
    data = dict(settings)
    encoding = data.pop("encoding", {})
    if encoding.get("size") is not None:
        encoding = {**encoding, "size": tuple(encoding["size"])}
    edits = dict(data.pop("edits", {}))
    edits["color"] = VideoColorOptions(**edits.get("color", {}))
    frames = data.pop("frames", {})
    picture = dict(data.pop("picture_video", {}))
    if picture.get("soundtrack") is not None:
        picture["soundtrack"] = _path(picture["soundtrack"], folder)
    tracks = dict(data.pop("tracks", {}))
    for key in ("extract_kinds", "extract_indices"):
        if key in tracks:
            tracks[key] = tuple(tracks[key])
    tags = dict(data.pop("tags", {}))
    if "fields" in tags:
        tags["fields"] = tuple(tuple(field) for field in tags["fields"])
    if tags.get("cover") is not None:
        tags["cover"] = _path(tags["cover"], folder)
    for key, option_type in (("watermark", WatermarkOptions), ("subtitle", SubtitleOptions), ("music", MusicOptions)):
        if data.get(key) is not None:
            asset = dict(data[key])
            if asset.get("source") is not None:
                asset["source"] = _path(asset["source"], folder)
            if key == "watermark" and asset.get("offset") is not None:
                asset["offset"] = tuple(asset["offset"])
            data[key] = option_type(**asset)
    if data.get("intro") is not None:
        data["intro"] = IntroOptions(**data["intro"])
    if data.get("region") is not None:
        data["region"] = tuple(data["region"])
    if "additional_regions" in data:
        data["additional_regions"] = tuple(tuple(region) for region in data["additional_regions"])
    if "join_gaps" in data:
        data["join_gaps"] = tuple(data["join_gaps"])
    if data.get("midi_soundfont") is not None:
        data["midi_soundfont"] = _path(data["midi_soundfont"], folder)
    configuration = MediaOptions(
        **data, output_dir=output, encoding=EncodingOptions(**encoding), edits=EditOptions(**edits),
        frames=FrameExportOptions(**frames), picture_video=PictureVideoOptions(**picture),
        tracks=TrackOptions(**tracks), tags=MediaTagOptions(**tags),
    )
    if not _matches(configuration, MediaOptions):
        raise ValueError(tr("Bir ayarın veri türü veya sayısal değeri geçersiz."))
    return configuration


def load_media_plan(document: Path) -> MediaPlan:
    document = document.expanduser().absolute()
    paths, settings = _read(document, "media")
    if not paths:
        raise QueuePlanError(tr("Medya kuyruğunda kaynak dosya bulunamadı."))
    try:
        paths = list(dict.fromkeys(path.resolve() for path in paths))
        output_value = settings.get("output_dir")
        output = _path(output_value, document.parent) if output_value is not None else None
        configurations = [
            _configuration(data, document.parent, output or paths[0].parent / "Formatlas")
            for data in settings["configurations"]
        ]
        if not configurations:
            raise ValueError(tr("Çıktı ayarı bulunamadı."))
        base = configurations[0]
        labels = {configuration.output_label.casefold() if configuration.output_label is not None else None
                  for configuration in configurations}
        if len(labels) != len(configurations) or (len(configurations) > 1 and None in labels):
            raise ValueError(tr("Çıktı profillerinin adları eşsiz olmalı."))
        for configuration in configurations:
            possible = replace(base, output_format=configuration.output_format, encoding=configuration.encoding,
                               hls_segment=configuration.hls_segment, output_label=configuration.output_label,
                               join_gaps=configuration.join_gaps, midi_soundfont=configuration.midi_soundfont)
            if configuration != possible:
                raise ValueError(tr("Çıktı profilleri aynı işlemi ve düzenleme ayarlarını kullanmalı."))
        tracks = {}
        sources = set(paths)
        for path_text, indices in settings.get("tracks", []):
            path = _path(path_text, document.parent).resolve()
            if path not in sources or any(type(index) is not int or index < 0 for index in indices):
                raise ValueError(tr("Geçersiz kanal seçimi."))
            tracks[path] = tuple(indices)
    except (AttributeError, KeyError, OverflowError, TypeError, ValueError, MediaError) as error:
        raise QueuePlanError(tr("Medya kuyruğundaki ayarlar okunamadı. {error}", error=error)) from error
    return MediaPlan(paths, configurations, output, tracks)
