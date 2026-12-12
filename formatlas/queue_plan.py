"""Read and write ordered, reusable Formatlas conversion queues."""

import json
import tempfile
from dataclasses import asdict
from pathlib import Path

from .converter import ConversionOptions, ResizeOptions
from .i18n import N_, tr
from .photo_adjustments import PhotoAdjustments


QUEUE_FILTER = N_("Formatlas kuyruğu (*.fmtqueue)")
QUEUE_SUFFIX = ".fmtqueue"


class QueuePlanError(ValueError):
    pass


def _portable(path: Path, folder: Path) -> str:
    absolute = path.expanduser().absolute()
    return str(absolute.relative_to(folder)) if absolute.is_relative_to(folder) else str(absolute)


def _path(text: str, folder: Path) -> Path:
    if not isinstance(text, str) or not text or "\0" in text:
        raise QueuePlanError(tr("Kuyruktaki dosya yolu geçersiz."))
    value = Path(text)
    if value.anchor and not value.is_absolute():
        raise QueuePlanError(tr("Kuyruktaki sürücü yolu geçersiz."))
    return value if value.is_absolute() else folder / value


def _write(destination: Path, payload: dict):
    temporary = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=destination.parent,
                                         prefix=".formatlas-", suffix=".part", delete=False) as output:
            temporary = Path(output.name)
            json.dump(payload, output, ensure_ascii=False, indent=2, allow_nan=False)
            output.write("\n")
        temporary.replace(destination)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _read(document: Path, kind: str) -> tuple[list[Path], dict]:
    try:
        payload = json.loads(document.read_text(encoding="utf-8-sig"))
    except (json.JSONDecodeError, UnicodeError, RecursionError) as error:
        raise QueuePlanError(tr("Formatlas kuyruk dosyası okunamadı.")) from error
    if (not isinstance(payload, dict) or type(payload.get("formatlas_queue")) is not int
            or payload["formatlas_queue"] != 1 or payload.get("kind") != kind
            or not isinstance(payload.get("files"), list) or not isinstance(payload.get("options"), dict)):
        raise QueuePlanError(tr("Bu dosya seçilen araç için geçerli bir Formatlas kuyruğu içermiyor."))
    return [_path(text, document.parent) for text in payload["files"]], payload["options"]


def save_image_plan(destination: Path, sources: list[Path], options: ConversionOptions):
    destination = destination.expanduser().absolute()
    settings = asdict(options)
    settings["output_dir"] = _portable(options.output_dir, destination.parent) if options.output_dir else None
    _write(destination, {
        "formatlas_queue": 1,
        "kind": "images",
        "files": [_portable(source, destination.parent) for source in sources],
        "options": settings,
    })


def load_image_plan(document: Path) -> tuple[list[Path], ConversionOptions]:
    document = document.expanduser().absolute()
    paths, settings = _read(document, "images")
    try:
        output = settings.get("output_dir")
        settings["output_dir"] = _path(output, document.parent) if output is not None else None
        resize = settings.get("resize", {})
        adjustments = settings.get("adjustments", {})
        if any(resize.get(key) is not None and type(resize[key]) is not int for key in ("width", "height", "percent")):
            raise ValueError
        for key in ("quality", "rotation", "max_output_bytes"):
            if settings.get(key) is not None and type(settings[key]) is not int:
                raise ValueError
        if (not isinstance(settings.get("keep_metadata", False), bool)
                or any(not isinstance(resize.get(key, True), bool) for key in ("prevent_upscale", "keep_aspect_ratio"))
                or not isinstance(adjustments.get("auto_tone", False), bool)):
            raise ValueError
        settings["resize"] = ResizeOptions(**resize)
        settings["adjustments"] = PhotoAdjustments(**adjustments)
        options = ConversionOptions(**settings)
    except (AttributeError, TypeError, ValueError) as error:
        raise QueuePlanError(tr("Kuyruktaki görsel ayarları geçersiz.")) from error
    return paths, options
