"""UI bağımsız dönüştürme motoru. Kaynak dosyalara asla yazmaz."""

from __future__ import annotations

import errno
import os
import shutil
import tempfile
import warnings
from contextlib import ExitStack
from dataclasses import dataclass, field
from io import BytesIO
from pathlib import Path
from typing import BinaryIO
from xml.dom import minidom
from xml.parsers.expat import ExpatError

from PIL import Image, ImageCms, ImageOps, PngImagePlugin, UnidentifiedImageError, features
from pillow_heif import register_heif_opener

from .i18n import tr
from .photo_adjustments import PhotoAdjustments, adjust_photo, tone_curve
from .svg import GRAY16_MODES, SVG_MODES, compose_orientation, oriented_size, srgb_rgba, write_exact_svg, write_traced_svg

register_heif_opener()

CAMERA_RAW_EXTENSIONS = frozenset({
    ".3fr", ".arw", ".cr2", ".cr3", ".crw", ".dcr", ".dng", ".erf", ".iiq", ".kdc",
    ".mef", ".mos", ".mrw", ".nef", ".nrw", ".orf", ".pef", ".raf", ".raw",
    ".rw2", ".rwl", ".sr2", ".srf", ".srw", ".x3f",
})

SUPPORTED_EXTENSIONS = frozenset({
    ".heic", ".heif", ".heics", ".heifs", ".hif", ".jpg", ".jpeg", ".png",
    ".webp", ".avif", ".avifs", ".bmp", ".tif", ".tiff", ".gif", ".tga", ".ico",
}) | CAMERA_RAW_EXTENSIONS
OUTPUT_FORMATS = {
    "JPG": ("JPEG", ".jpg"),
    "JPEG": ("JPEG", ".jpeg"),
    "PNG": ("PNG", ".png"),
    "WEBP": ("WEBP", ".webp"),
    "AVIF": ("AVIF", ".avif"),
    "BMP": ("BMP", ".bmp"),
    "TIFF": ("TIFF", ".tiff"),
    "GIF": ("GIF", ".gif"),
    "TGA": ("TGA", ".tga"),
    "ICO": ("ICO", ".ico"),
    "SVG": ("SVG", ".svg"),
}
INPUT_FORMATS = ("HEIF", "JPEG", "PNG", "WEBP", "AVIF", "BMP", "TIFF", "GIF", "TGA", "ICO")
QUALITY_FORMATS = frozenset({"JPG", "JPEG", "WEBP", "AVIF"})
NO_EXIF_FORMATS = frozenset({"BMP", "ICO", "GIF", "TGA"})
ROTATIONS = {0: 1, 90: 6, 180: 3, 270: 8}
MIRRORS = {"none": 1, "horizontal": 2, "vertical": 4, "both": 3}
_TRANSPOSE = {
    2: Image.Transpose.FLIP_LEFT_RIGHT, 3: Image.Transpose.ROTATE_180, 4: Image.Transpose.FLIP_TOP_BOTTOM,
    5: Image.Transpose.TRANSPOSE, 6: Image.Transpose.ROTATE_270, 7: Image.Transpose.TRANSVERSE,
    8: Image.Transpose.ROTATE_90,
}
ICON_EDGES = (16, 24, 32, 48, 64, 128, 256)
# TIFF can also store higher precision grayscale and CMYK directly.
TIFF_NATIVE_MODES = frozenset({"1", "L", "LA", "I", "I;16", "I;16B", "I;16L", "F", "RGB", "RGBA", "CMYK"})
TIFF_EXIF_TAGS = (270, 271, 272, 306, 315, 33432, 34665, 34853)
MAX_RESIZE_SIDE = 30_000
MAX_RESIZE_PIXELS = 80_000_000
XMP_FORMATS = frozenset({"JPEG", "PNG", "WEBP"})
_XMP_GEOMETRY = {
    ("http://ns.adobe.com/tiff/1.0/", "Orientation"),
    ("http://ns.adobe.com/tiff/1.0/", "ImageWidth"),
    ("http://ns.adobe.com/tiff/1.0/", "ImageLength"),
    ("http://ns.adobe.com/exif/1.0/", "PixelXDimension"),
    ("http://ns.adobe.com/exif/1.0/", "PixelYDimension"),
}


class ConversionError(Exception):
    """Kullanıcıya gösterilebilecek bir dönüştürme hatası."""


@dataclass(frozen=True)
class ResizeOptions:
    mode: str = "original"
    width: int | None = None
    height: int | None = None
    percent: int = 100
    keep_aspect_ratio: bool = True
    prevent_upscale: bool = True

    def __post_init__(self) -> None:
        if self.mode not in ("original", "pixels", "percent"):
            raise ValueError(tr("Boyutlandırma modu original, pixels veya percent olmalı."))
        if not 1 <= self.percent <= 1000:
            raise ValueError(tr("Boyut yüzdesi 1 ile 1000 arasında olmalı."))
        for dimension in (self.width, self.height):
            if dimension is not None and not 1 <= dimension <= MAX_RESIZE_SIDE:
                raise ValueError(tr("Piksel ölçüleri 1 ile {maximum} arasında olmalı.", maximum=MAX_RESIZE_SIDE))
        if self.mode == "pixels":
            if self.width is None and self.height is None:
                raise ValueError(tr("En az bir piksel ölçüsü girin."))
            if not self.keep_aspect_ratio and (self.width is None or self.height is None):
                raise ValueError(tr("En-boy oranı korunmuyorsa genişlik ve yüksekliği birlikte girin."))


def calculate_resize(size: tuple[int, int], options: ResizeOptions) -> tuple[int, int]:
    """Yönü düzeltilmiş görseli kırpmadan hedef ölçülerini hesapla."""
    width, height = size
    if options.mode == "original":
        return size
    if options.mode == "percent":
        scale = options.percent / 100
    elif options.keep_aspect_ratio:
        scales = []
        if options.width is not None:
            scales.append(options.width / width)
        if options.height is not None:
            scales.append(options.height / height)
        scale = min(scales)
    else:
        target_width, target_height = options.width, options.height
        if options.prevent_upscale:
            target_width = min(target_width, width)
            target_height = min(target_height, height)
        target = (target_width, target_height)
        return _validate_resize(size, target)
    if options.prevent_upscale:
        scale = min(scale, 1)
    target = (max(1, round(width * scale)), max(1, round(height * scale)))
    return _validate_resize(size, target)


def _validate_resize(original: tuple[int, int], target: tuple[int, int]) -> tuple[int, int]:
    if target != original and (max(target) > MAX_RESIZE_SIDE or target[0] * target[1] > MAX_RESIZE_PIXELS):
        raise ValueError(tr("Hedef görsel en fazla 30.000 px kenar ve 80 milyon piksel olabilir. Daha küçük ölçüler seçin."))
    return target


@dataclass(frozen=True)
class ConversionOptions:
    output_format: str = "JPG"
    output_dir: Path | None = None
    quality: int = 90
    keep_metadata: bool = False
    resize: ResizeOptions = field(default_factory=ResizeOptions)
    svg_mode: str = "exact"
    rotation: int = 0
    mirror: str = "none"
    max_output_bytes: int | None = None
    adjustments: PhotoAdjustments = field(default_factory=PhotoAdjustments)

    def __post_init__(self) -> None:
        object.__setattr__(self, "output_format", self.output_format.upper())
        if self.output_format not in OUTPUT_FORMATS:
            raise ValueError(tr("Çıktı biçimi şunlardan biri olmalı: {formats}.", formats=", ".join(OUTPUT_FORMATS)))
        if self.svg_mode not in SVG_MODES:
            raise ValueError(tr("SVG modu exact, color veya mono olmalı."))
        if self.output_format == "SVG" and self.svg_mode != "exact" and self.keep_metadata:
            raise ValueError(tr("SVG için çekim bilgileri yalnızca Birebir modunda korunabilir."))
        if self.output_format == "SVG" and self.adjustments != PhotoAdjustments():
            raise ValueError(tr("Görsel iyileştirme için raster çıktı seçin."))
        if self.output_format in NO_EXIF_FORMATS and self.keep_metadata:
            raise ValueError(tr("{format} çıktısında çekim bilgileri korunamaz.", format=self.output_format))
        if self.output_format == "ICO" and self.resize.mode != "original":
            raise ValueError(tr("ICO çıktısı standart simge boyutlarını otomatik oluşturur."))
        if not 1 <= self.quality <= 100:
            raise ValueError(tr("Kalite 1 ile 100 arasında olmalı."))
        if self.max_output_bytes is not None and (self.output_format not in QUALITY_FORMATS or self.max_output_bytes < 1):
            raise ValueError(tr("Dosya boyutu sınırı için JPG, JPEG, WebP veya AVIF seçin ve pozitif bir değer girin."))
        if self.rotation not in ROTATIONS or self.mirror not in MIRRORS:
            raise ValueError(tr("Geçerli bir döndürme ve aynalama yönü seçin."))
        if self.output_dir is not None:
            object.__setattr__(self, "output_dir", Path(self.output_dir).expanduser())

    @property
    def orientation(self) -> int:
        return compose_orientation(ROTATIONS[self.rotation], MIRRORS[self.mirror])


@dataclass(frozen=True)
class ConversionResult:
    source: Path
    destination: Path
    source_bytes: int
    output_bytes: int
    width: int
    height: int
    multiple_frames: bool = False
    animation_preserved: bool = False
    applied_quality: int | None = None


def collect_files(paths: list[Path]) -> tuple[list[Path], int]:
    """Klasörlerin doğrudan içindeki desteklenen dosyaları topla, tekrarları ayıkla."""
    found: list[Path] = []
    seen: set[Path] = set()
    ignored = 0
    for raw_path in paths:
        path = Path(raw_path).expanduser()
        if path.is_dir():
            candidates = sorted(path.iterdir(), key=lambda entry: entry.name.casefold())
        else:
            candidates = [path]
        for candidate in candidates:
            if candidate.is_file() and candidate.suffix.lower() in SUPPORTED_EXTENSIONS:
                resolved = candidate.resolve()
                if resolved not in seen:
                    seen.add(resolved)
                    found.append(resolved)
            else:
                ignored += 1
    return found, ignored


def _publish(temporary: Path, directory: Path, stem: str, extension: str) -> Path:
    """Tam kodlanmış dosyayı mevcut bir dosyayı değiştirmeden yayınla."""
    counter = 0
    while True:
        name = f"{stem}{f' ({counter})' if counter else ''}{extension}"
        destination = directory / name
        try:
            if os.name == "nt":
                # Windows'ta rename, hedef varsa FileExistsError verir.
                temporary.rename(destination)
            else:
                try:
                    os.link(temporary, destination)
                except OSError as error:
                    if error.errno not in (errno.EPERM, errno.ENOTSUP, errno.EXDEV):
                        raise
                    with destination.open("xb") as target:
                        try:
                            with temporary.open("rb") as source:
                                shutil.copyfileobj(source, target)
                        except BaseException:
                            target.close()
                            destination.unlink(missing_ok=True)
                            raise
                temporary.unlink()
            return destination
        except FileExistsError:
            counter += 1


def _publish_directory(staged: Path, root: Path, stem: str) -> Path:
    """Publish a directory of related outputs without replacing an existing folder."""
    counter = 0
    while True:
        target = root / (f"{stem} ({counter})" if counter else stem)
        try:
            if os.name == "nt":
                staged.rename(target)
            else:
                target.mkdir()
                try:
                    staged.rename(target)
                except OSError:
                    target.rmdir()
                    raise
            return target
        except FileExistsError:
            counter += 1


def _oriented_image(original: Image.Image, orientation: int) -> Image.Image:
    image = ImageOps.exif_transpose(original)
    operation = _TRANSPOSE.get(orientation)
    if operation is None:
        return image
    with image:
        return image.transpose(operation)


def _encode_svg(source: Path, handle: BinaryIO, options: ConversionOptions) -> tuple[int, int, bool]:
    with source.open("rb") as png, Image.open(png, formats=("PNG",)) as original:
        multiple_frames = getattr(original, "is_animated", False)
        original.load()
        exif = original.getexif()
        adjustment = options.orientation
        orientation = compose_orientation(exif.get(274, 1), adjustment)
        size = calculate_resize(oriented_size(original.size, orientation), options.resize)
        if options.svg_mode == "exact":
            # The SVG applies orientation itself, so the PNG's EXIF cannot apply it again.
            if 274 in exif:
                del exif[274]
            metadata = exif.tobytes()[6:] if options.keep_metadata and exif else b""
            write_exact_svg(handle, png, original.size, size, orientation, metadata)
        else:
            with _oriented_image(original, adjustment) as image:
                write_traced_svg(handle, image, size, options.svg_mode)
        return *size, multiple_frames


def icon_frame(rgba: Image.Image, edge: int) -> Image.Image:
    scale = edge / max(rgba.size)
    size = tuple(max(1, round(side * scale)) for side in rgba.size)
    with rgba.resize(size, Image.Resampling.LANCZOS, reducing_gap=3.0) as fitted:
        frame = Image.new("RGBA", (edge, edge))
        offset = ((edge - fitted.width) // 2, (edge - fitted.height) // 2)
        frame.paste(fitted, offset)
    return frame


def write_ico(image: Image.Image, handle: BinaryIO, icc_profile: bytes | None = None) -> None:
    with ExitStack() as frames_context:
        rgba = frames_context.enter_context(image.convert("RGBA"))
        frames = []
        for edge in ICON_EDGES:
            frame = frames_context.enter_context(icon_frame(rgba, edge))
            if icc_profile:
                frame.info["icc_profile"] = icc_profile
            frames.append(frame)
        frames[-1].save(handle, format="ICO", sizes=[frame.size for frame in frames], append_images=frames[:-1])


def _exif_directory(source: Image.Exif, tag: int) -> dict:
    value = source.get(tag)
    return value if isinstance(value, dict) else source.get_ifd(tag)


def _tiff_exif(source: Image.Exif) -> Image.Exif:
    # The encoder writes its own image layout tags. Only carry over descriptive tags.
    result = Image.Exif()
    for tag in TIFF_EXIF_TAGS:
        if tag in source:
            if tag in (34665, 34853):
                directory = dict(_exif_directory(source, tag))
                if tag == 34665 and 40965 in directory and not isinstance(directory[40965], dict):
                    directory[40965] = source.get_ifd(40965)
                result[tag] = directory
            else:
                result[tag] = source[tag]
    return result


def _camera_exif(stream: BinaryIO, raw) -> Image.Exif | None:
    import rawpy

    def from_tiff() -> Image.Exif:
        stream.seek(0)
        if stream.read(4) not in (b"II*\0", b"MM\0*"):
            return Image.Exif()
        stream.seek(0)
        tags = Image.Exif()
        tags.load_from_fp(stream)
        return _tiff_exif(tags)

    def from_preview() -> Image.Exif:
        preview = raw.extract_thumb()
        if preview.format == rawpy.ThumbFormat.JPEG:
            with Image.open(BytesIO(preview.data), formats=("JPEG",)) as thumbnail:
                return _tiff_exif(thumbnail.getexif())
        return Image.Exif()

    for read in (from_tiff, from_preview):
        try:
            tags = read()
            if not tags:
                continue
            if 34665 in tags:
                detail = dict(tags[34665])
                detail.pop(37500, None)  # Maker notes can contain offsets into the RAW file.
                detail.pop(40965, None)
                tags[34665] = detail
            return tags
        except (rawpy.LibRawError, OSError, SyntaxError, ValueError, TypeError, Image.DecompressionBombError,
                Image.DecompressionBombWarning):
            pass
    return None


def open_raster(source: Path, *, keep_metadata: bool = False) -> Image.Image:
    if source.suffix.lower() not in CAMERA_RAW_EXTENSIONS:
        return Image.open(source, formats=INPUT_FORMATS)
    import rawpy

    try:
        with source.open("rb") as stream, rawpy.imread(stream) as raw:
            size = raw.sizes
            if Image.MAX_IMAGE_PIXELS is not None and size.iwidth * size.iheight > Image.MAX_IMAGE_PIXELS:
                raise Image.DecompressionBombError(tr("RAW görüntüsü güvenli piksel sınırını aşıyor."))
            # LibRaw needs to read CR3 thumbnail data before running the RAW development pipeline.
            tags = _camera_exif(stream, raw) if keep_metadata else None
            pixels = raw.postprocess(use_camera_wb=True, output_color=rawpy.ColorSpace.sRGB, gamma=(2.4, 12.92))
            image = Image.fromarray(pixels)
            image.info["icc_profile"] = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
            if tags:
                tags[256], tags[257] = image.size
                if 34665 in tags:
                    detail = tags[34665]
                    detail[40962], detail[40963] = image.size
                image.info["exif"] = tags.tobytes()
            return image
    except rawpy.LibRawError as error:
        raise UnidentifiedImageError(tr("RAW dosyasının kamera biçimi okunamadı.")) from error


def _encode_gif(original: Image.Image, handle: BinaryIO, options: ConversionOptions) -> tuple[int, int, bool, bool]:
    count = getattr(original, "n_frames", 1)
    has_animation = count > 1 and original.format in ("GIF", "PNG", "WEBP", "AVIF")
    start = int(has_animation and original.format == "PNG" and original.info.get("default_image", False))
    stop = count if has_animation else 1
    animated = stop - start > 1
    loop = original.info.get("loop")
    if original.format != "GIF" and loop:
        loop = (loop - 1) or None
    frames = []
    durations = []
    orientation = options.orientation
    adjustments = options.adjustments
    adjust = adjustments != PhotoAdjustments()
    curve = None
    with ExitStack() as cleanup:
        for index in range(start, stop):
            original.seek(index)
            with _oriented_image(original, orientation) as image, srgb_rgba(image) as rgba:
                duration = original.info.get("duration")
                durations.append(max(10, round(duration / 10) * 10) if duration is not None else 100)
                size = calculate_resize(rgba.size, options.resize)
                if size[0] * size[1] * (stop - start) > MAX_RESIZE_PIXELS:
                    raise ConversionError(tr("GIF kareleri toplam 80 milyon pikseli aşıyor. Boyutlandırmayı kullanın."))
                with ExitStack() as temporary:
                    if size != rgba.size:
                        rgba = temporary.enter_context(rgba.resize(size, Image.Resampling.LANCZOS, reducing_gap=3.0))
                    if adjust:
                        if adjustments.auto_tone and curve is None:
                            curve = tone_curve(rgba)
                        rgba = temporary.enter_context(adjust_photo(rgba, adjustments, curve))
                    with rgba.convert("RGB") as rgb, rgba.getchannel("A") as alpha:
                        # GIF has binary transparency. Reserve one palette entry for transparent pixels.
                        frame = cleanup.enter_context(rgb.quantize(colors=255))
                        with alpha.point(lambda value: 255 if value < 128 else 0) as transparent:
                            frame.paste(255, mask=transparent)
                        frames.append(frame)
        frames[0].save(
            handle, format="GIF", save_all=animated, append_images=frames[1:] if animated else [],
            duration=durations if animated else durations[0], loop=loop, disposal=2,
            transparency=255, background=255, optimize=False,
        )
    return *size, count > 1, animated


def _save_raster(image: Image.Image, handle: BinaryIO, pillow_format: str, save_options: dict) -> None:
    try:
        image.save(handle, format=pillow_format, **save_options)
    except OSError as error:
        if pillow_format != "JPEG" or not save_options.get("optimize") or str(error) != "broken data stream when writing image file":
            raise
        # The optimized JPEG writer's buffer can be too small for high-entropy images with full chroma.
        handle.seek(0)
        handle.truncate()
        image.save(handle, format=pillow_format, **{**save_options, "optimize": False})


def _save_with_size_limit(image: Image.Image, handle: BinaryIO, pillow_format: str, save_options: dict, maximum: int) -> int:
    def encode(quality: int) -> int:
        handle.seek(0)
        handle.truncate()
        _save_raster(image, handle, pillow_format, {**save_options, "quality": quality})
        return handle.tell()

    upper = save_options["quality"]
    if encode(upper) <= maximum:
        return upper
    initial = upper
    lower = 0
    while upper - lower > 1:
        quality = (lower + upper) // 2
        if encode(quality) <= maximum:
            lower = quality
        else:
            upper = quality
    # Encoders can change their coding choices between neighboring qualities.
    for quality in range(min(initial - 1, upper + 3), lower, -1):
        if encode(quality) <= maximum:
            return quality
    if lower and encode(lower) <= maximum:
        return lower
    raise ConversionError(tr("Görsel seçilen dosya boyutuna sığmıyor. Sınırı yükseltin veya görseli küçültün."))


def _raster_xmp(image: Image.Image) -> bytes | None:
    packet = image.info.get("xmp") or image.info.get("XML:com.adobe.xmp")
    if not packet and isinstance(image, PngImagePlugin.PngImageFile):
        packet = image.text.get("XML:com.adobe.xmp")
    if not packet:
        packet = image.getexif().get(700)
    if not packet:
        return None
    try:
        with minidom.parseString(packet) as document:
            for node in document.getElementsByTagName("*"):
                for namespace, name in _XMP_GEOMETRY:
                    if node.hasAttributeNS(namespace, name):
                        node.removeAttributeNS(namespace, name)
                if (node.namespaceURI, node.localName) in _XMP_GEOMETRY:
                    node.parentNode.removeChild(node)
            return document.toxml(encoding="utf-8")
    except (ExpatError, TypeError, ValueError) as error:
        raise ConversionError(tr("XMP bilgisi okunamadı. Tarifte XMP’yi kaldırmayı seçin.")) from error


def _encode_raster(
    source: Path, handle: BinaryIO, options: ConversionOptions, pillow_format: str,
    *, keep_xmp: bool | None = None, keep_icc: bool = True,
) -> tuple[int, int, bool, int | None]:
    with open_raster(source, keep_metadata=options.keep_metadata) as original:
        multiple_frames = getattr(original, "n_frames", 1) > 1
        original_size = original.size
        orientation = options.orientation
        xmp = _raster_xmp(original) if keep_xmp else None
        tiff_metadata = (
            _tiff_exif(original.getexif()) if keep_xmp is not None and options.keep_metadata and original.format == "TIFF"
            else None
        )
        embedded_icc = original.getexif().get(34675) if keep_xmp is not None and keep_icc else None
        image = _oriented_image(original, orientation)
    try:
        is_tiff = pillow_format == "TIFF"
        exif = image.getexif() if options.keep_metadata and tiff_metadata is None else tiff_metadata
        if exif is not None and keep_xmp is not None:
            exif.pop(700, None)
            exif.pop(34675, None)
            if 34665 in exif:
                tags = _exif_directory(exif, 34665)
                tags.pop(700, None)
                tags.pop(34675, None)
        if exif is not None and is_tiff:
            exif = _tiff_exif(exif)
        icc_profile = image.info.get("icc_profile") or (embedded_icc if isinstance(embedded_icc, bytes) else None)
        adjust = options.adjustments != PhotoAdjustments()
        before_resize = image.size
        target_size = calculate_resize(before_resize, options.resize)
        transparency = image.info.get("transparency")
        # Prefer native 16-bit samples for PNG and TIFF. Resizing a color-keyed scan
        # requires expanding the key to an alpha channel before resampling.
        preserve_png_scan = (
            pillow_format == "PNG" and image.mode in GRAY16_MODES and not adjust
            and (transparency is None or target_size == before_resize)
        )
        if preserve_png_scan and image.mode != "I;16":
            with image.convert("I") as samples:
                converted = samples.convert("I;16")
            image.close()
            image = converted
        elif image.mode in GRAY16_MODES and not preserve_png_scan and (not is_tiff or adjust or transparency is not None):
            converted = srgb_rgba(image, profile=icc_profile)
            if transparency is None:
                with converted:
                    converted = converted.convert("RGB")
            image.close()
            image = converted
            if icc_profile:
                icc_profile = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
        if image.mode == "CMYK" and (not is_tiff or adjust):
            # CMYK profili RGB piksellerin üzerine kopyalanmamalı.
            if icc_profile:
                srgb = ImageCms.createProfile("sRGB")
                converted = ImageCms.profileToProfile(image, ImageCms.ImageCmsProfile(BytesIO(icc_profile)), srgb, outputMode="RGB")
                icc_profile = ImageCms.ImageCmsProfile(srgb).tobytes()
            else:
                converted = image.convert("RGB")
            image.close()
            image = converted
        if adjust:
            adjusted = adjust_photo(image, options.adjustments)
            if image.mode not in ("RGB", "RGBA", "P"):
                icc_profile = None
            image.close()
            image = adjusted

        has_alpha = "A" in image.getbands() or "transparency" in image.info
        native_modes = TIFF_NATIVE_MODES if is_tiff else ("RGB", "RGBA")
        alpha_modes = ("RGBA", "LA") if is_tiff else ("RGBA",)
        requires_conversion = image.mode not in native_modes or (has_alpha and image.mode not in alpha_modes)
        if pillow_format in ("JPEG", "BMP"):
            if has_alpha:
                flattened = Image.new("RGB", image.size, "white")
                with image.convert("RGBA") as rgba, rgba.getchannel("A") as alpha:
                    flattened.paste(rgba, mask=alpha)
                if image.mode not in ("RGB", "RGBA", "P"):
                    icc_profile = None
                image.close()
                image = flattened
            elif image.mode != "RGB":
                converted = image.convert("RGB")
                if image.mode != "P":
                    icc_profile = None
                image.close()
                image = converted
        elif requires_conversion and not preserve_png_scan:
            converted = image.convert("RGBA" if has_alpha else "RGB")
            if image.mode not in ("RGB", "RGBA", "P"):
                icc_profile = None
            image.close()
            image = converted

        if pillow_format == "ICO":
            write_ico(image, handle, icc_profile)
            return ICON_EDGES[-1], ICON_EDGES[-1], multiple_frames, None

        if target_size != image.size:
            resized = image.resize(target_size, Image.Resampling.LANCZOS, reducing_gap=3.0)
            image.close()
            image = resized
        if exif is not None and (target_size != original_size or target_size != before_resize or orientation != 1):
            # Keep stored dimensions aligned with the resized or rotated pixels.
            exif[256], exif[257] = target_size
            if 34665 in exif:
                exif_ifd = _exif_directory(exif, 34665)
                if 40965 in exif_ifd and not isinstance(exif_ifd[40965], dict):
                    exif_ifd[40965] = exif.get_ifd(40965)
                exif_ifd[40962], exif_ifd[40963] = target_size
                exif[34665] = exif_ifd

        metadata = exif.tobytes() if exif else b""
        if pillow_format in ("BMP", "TGA") and icc_profile:
            # These writers do not embed profiles; convert the displayed colors before saving.
            profile = ImageCms.ImageCmsProfile(BytesIO(icc_profile))
            ImageCms.profileToProfile(image, profile, ImageCms.createProfile("sRGB"), inPlace=True)
            icc_profile = None
        # info alanından EXIF/XMP'nin istemeden çıktıya geçmesini önle.
        image.info.clear()
        save_options: dict = {}
        if icc_profile and keep_icc:
            save_options["icc_profile"] = icc_profile
        if metadata:
            save_options["exif"] = metadata
        if xmp:
            if pillow_format == "PNG":
                pnginfo = PngImagePlugin.PngInfo()
                pnginfo.add_itxt("XML:com.adobe.xmp", xmp.decode("utf-8"))
                save_options["pnginfo"] = pnginfo
            else:
                save_options["xmp"] = xmp
        if pillow_format == "JPEG":
            save_options.update(quality=options.quality, subsampling=0, optimize=True)
        elif pillow_format == "WEBP":
            save_options.update(quality=options.quality, method=4)
        elif pillow_format == "AVIF":
            save_options.update(quality=options.quality, subsampling="4:4:4", speed=6, max_threads=4)
        elif pillow_format == "TIFF":
            # Pillow's raw TIFF writer preserves nested EXIF and GPS directories.
            if not metadata and features.check_codec("libtiff"):
                save_options["compression"] = "tiff_adobe_deflate"
        elif pillow_format == "PNG":
            save_options["compress_level"] = 6
            if preserve_png_scan and transparency is not None:
                save_options["transparency"] = transparency
        elif pillow_format == "TGA":
            save_options["compression"] = "tga_rle"

        applied_quality = None
        if options.max_output_bytes is not None:
            applied_quality = _save_with_size_limit(image, handle, pillow_format, save_options, options.max_output_bytes)
        else:
            _save_raster(image, handle, pillow_format, save_options)
        return *image.size, multiple_frames, applied_quality
    finally:
        image.close()


def convert_image(
    source: Path, options: ConversionOptions, *, keep_xmp: bool | None = None, keep_icc: bool = True,
) -> ConversionResult:
    source = Path(source).expanduser().resolve()
    if source.suffix.lower() not in SUPPORTED_EXTENSIONS:
        raise ConversionError(tr("Bu dosya türü desteklenmiyor."))
    if not source.is_file():
        raise ConversionError(tr("Kaynak dosya bulunamadı."))
    if options.output_format == "SVG" and source.suffix.lower() != ".png":
        raise ConversionError(tr("SVG çıktısı için kaynak dosya PNG olmalı."))

    destination_dir = options.output_dir or source.parent / "Formatlas"
    pillow_format, extension = OUTPUT_FORMATS[options.output_format]
    if keep_xmp and pillow_format not in XMP_FORMATS:
        raise ConversionError(tr("XMP bilgisi JPG, PNG ve WebP çıktılarında saklanabilir."))
    temporary: Path | None = None
    animation_preserved = False
    applied_quality = None
    try:
        source_bytes = source.stat().st_size
        destination_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(prefix=".formatlas-", suffix=".part", dir=destination_dir, delete=False) as handle:
            temporary = Path(handle.name)
            with warnings.catch_warnings():
                warnings.simplefilter("error", Image.DecompressionBombWarning)
                if pillow_format == "SVG":
                    width, height, multiple_frames = _encode_svg(source, handle, options)
                elif pillow_format == "GIF":
                    with open_raster(source) as original:
                        width, height, multiple_frames, animation_preserved = _encode_gif(original, handle, options)
                else:
                    width, height, multiple_frames, applied_quality = _encode_raster(
                        source, handle, options, pillow_format, keep_xmp=keep_xmp, keep_icc=keep_icc,
                    )
        if options.max_output_bytes is not None and temporary.stat().st_size > options.max_output_bytes:
            raise ConversionError(tr("Görsel seçilen dosya boyutuna sığmıyor."))
        destination = _publish(temporary, destination_dir, source.stem, extension)
        return ConversionResult(
            source, destination, source_bytes, destination.stat().st_size, width, height, multiple_frames, animation_preserved,
            applied_quality,
        )
    except (UnidentifiedImageError, SyntaxError) as error:
        raise ConversionError(tr("Görsel okunamadı. Dosya bozuk veya desteklenmeyen bir biçimde olabilir.")) from error
    except (Image.DecompressionBombError, Image.DecompressionBombWarning) as error:
        raise ConversionError(tr("Görsel güvenli işleme sınırından daha büyük.")) from error
    except PermissionError as error:
        raise ConversionError(tr("Dosyaya erişim izni yok. Çıktı klasörünü ve dosya izinlerini kontrol edin.")) from error
    except (OSError, ValueError, ImageCms.PyCMSError) as error:
        raise ConversionError(tr("Dönüştürme tamamlanamadı: {error}", error=error)) from error
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)

