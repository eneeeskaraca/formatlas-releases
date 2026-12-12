"""Self-contained SVG export from PNG, with lossless embedding or path tracing."""

from __future__ import annotations

import base64
import shutil
import struct
import subprocess
import sys
import tempfile
import zlib
from collections.abc import Callable
from io import BytesIO
from pathlib import Path
from typing import BinaryIO, Iterator

from PIL import Image, ImageCms, ImageOps

try:
    from .i18n import tr
except ImportError:
    def tr(source: str, /, **values) -> str:
        return source.format(**values) if values else source

SVG_MODES = ("exact", "color", "mono")
MAX_TRACE_PIXELS = 8_000_000
GRAY16_MODES = frozenset({"I;16", "I;16B", "I;16L"})
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
# Keep all standardized chunks that describe the pixels or their display.
PNG_DISPLAY_CHUNKS = frozenset({
    b"IHDR", b"PLTE", b"IDAT", b"IEND", b"tRNS", b"cHRM", b"gAMA", b"iCCP",
    b"sBIT", b"sRGB", b"cICP", b"mDCV", b"cLLI", b"bKGD", b"pHYs", b"sTER",
})
PNG_ANIMATION_CHUNKS = frozenset({b"acTL", b"fcTL", b"fdAT"})
PNG_FIXED_LENGTHS = {
    b"IHDR": 13, b"IEND": 0, b"cHRM": 32, b"gAMA": 4, b"sRGB": 1,
    b"cICP": 4, b"mDCV": 24, b"cLLI": 8, b"pHYs": 9, b"sTER": 1, b"acTL": 8, b"fcTL": 26,
}
CHUNK_HEADER = struct.Struct(">I4s")
CRC = struct.Struct(">I")
TRACE_WORKER_FLAG = "--_trace-svg"
_ORIENTATIONS = {
    1: (1, 0, 0, 1),
    2: (-1, 0, 0, 1),
    3: (-1, 0, 0, -1),
    4: (1, 0, 0, -1),
    5: (0, 1, 1, 0),
    6: (0, 1, -1, 0),
    7: (0, -1, -1, 0),
    8: (0, -1, 1, 0),
}


def oriented_size(size: tuple[int, int], orientation: int) -> tuple[int, int]:
    return size[::-1] if orientation in (5, 6, 7, 8) else size


def compose_orientation(original: int, adjustment: int) -> int:
    """Apply an EXIF-style orientation followed by a second orientation."""
    a, b, c, d = _ORIENTATIONS.get(original, _ORIENTATIONS[1])
    e, f, g, h = _ORIENTATIONS[adjustment]
    combined = (e * a + g * b, f * a + h * b, e * c + g * d, f * c + h * d)
    return next(code for code, matrix in _ORIENTATIONS.items() if matrix == combined)


def _read_exact(source: BinaryIO, count: int) -> bytes:
    data = source.read(count)
    if len(data) != count:
        raise ValueError(tr("PNG dosyası eksik veya bozuk."))
    return data


def _png_chunk(kind: bytes, payload: bytes) -> bytes:
    return CHUNK_HEADER.pack(len(payload), kind) + payload + CRC.pack(zlib.crc32(kind + payload))


def _valid_png_length(kind: bytes, length: int, color_type: int | None, palette_entries: int) -> bool:
    if kind in PNG_FIXED_LENGTHS:
        return length == PNG_FIXED_LENGTHS[kind]
    if kind == b"PLTE":
        return 3 <= length <= 768 and length % 3 == 0
    if kind == b"tRNS":
        return 1 <= length <= palette_entries if color_type == 3 else length == {0: 2, 2: 6}.get(color_type)
    if kind == b"bKGD":
        return length == {0: 2, 2: 6, 3: 1, 4: 2, 6: 6}.get(color_type)
    if kind == b"sBIT":
        return length == {0: 1, 2: 3, 3: 3, 4: 2, 6: 4}.get(color_type)
    if kind == b"fdAT":
        return length >= 4
    return True


def png_display_blocks(
    source: BinaryIO, exif: bytes, *, clean_copy: bool = False,
    icc_profile: bytes | None = None,
    select_metadata: Callable[[bytes, bytes], bool] | None = None,
    profile_normalized: Callable[[], None] | None = None,
) -> Iterator[bytes]:
    """Stream original PNG samples and color information, and omit private metadata."""
    source.seek(0)
    signature = _read_exact(source, len(PNG_SIGNATURE))
    if signature != PNG_SIGNATURE:
        raise ValueError(tr("Kaynak dosya geçerli bir PNG olmalı."))
    yield signature
    display_chunks = PNG_DISPLAY_CHUNKS | PNG_ANIMATION_CHUNKS if clean_copy else PNG_DISPLAY_CHUNKS
    color_type = None
    palette_entries = 0
    has_image_data = False
    has_profile = False
    while True:
        header = _read_exact(source, CHUNK_HEADER.size)
        length, kind = CHUNK_HEADER.unpack(header)
        keep = kind in display_chunks
        if clean_copy:
            if (kind == b"IHDR") != (color_type is None):
                raise ValueError(tr("PNG görüntü başlığı eksik veya birden çok kez yazılmış."))
            if not keep and kind[:1].isupper():
                raise ValueError(tr("PNG desteklenmeyen bir görüntü bloğu içeriyor."))
            if keep and not _valid_png_length(kind, length, color_type, palette_entries):
                raise ValueError(tr("PNG görüntü bloğunun uzunluğu geçersiz."))
            if kind == b"PLTE":
                palette_entries = length // 3
        if select_metadata is not None and (not keep or kind == b"iCCP"):
            prefix = b""
            if kind in (b"tEXt", b"zTXt", b"iTXt"):
                prefix = _read_exact(source, min(length, 80))
                source.seek(-len(prefix), 1)
            keep = select_metadata(kind, prefix)
        if kind == b"IDAT":
            has_image_data = True
        replace_profile = clean_copy and keep and kind == b"iCCP" and icc_profile is not None
        copy_original = keep and not replace_profile
        if copy_original:
            yield header
        checksum = zlib.crc32(kind)
        while length:
            data = _read_exact(source, min(length, 64 * 1024))
            length -= len(data)
            checksum = zlib.crc32(data, checksum)
            if clean_copy and kind == b"IHDR":
                color_type = data[9]
            if copy_original:
                yield data
        original_crc = _read_exact(source, CRC.size)
        if checksum != CRC.unpack(original_crc)[0]:
            raise ValueError(tr("PNG dosyasının bütünlük kontrolü başarısız oldu."))
        if replace_profile:
            if not icc_profile or has_profile:
                raise ValueError(tr("PNG renk profili eksik, bozuk veya birden çok kez yazılmış."))
            replacement = _png_chunk(b"iCCP", b"ICC Profile\0\0" + zlib.compress(icc_profile))
            yield replacement
            has_profile = True
            if profile_normalized is not None and (replacement[:8] != header or replacement[-4:] != original_crc):
                profile_normalized()
        elif copy_original:
            yield original_crc
        if kind == b"IHDR" and exif:
            yield _png_chunk(b"eXIf", exif)
        if kind == b"IEND":
            if clean_copy and not has_image_data:
                raise ValueError(tr("PNG görüntü verisi eksik."))
            return


def write_exact_svg(
    target: BinaryIO, source: BinaryIO, original_size: tuple[int, int],
    output_size: tuple[int, int], orientation: int, exif: bytes,
) -> None:
    image_width, image_height = original_size
    width, height = output_size
    view_width, view_height = oriented_size(original_size, orientation)
    transform = ""
    if orientation != 1 and orientation in _ORIENTATIONS:
        a, b, c, d = _ORIENTATIONS[orientation]
        x = image_width * (a < 0) + image_height * (c < 0)
        y = image_width * (b < 0) + image_height * (d < 0)
        transform = f' transform="matrix({a} {b} {c} {d} {x} {y})"'
    rendering = ''
    if transform and output_size == (view_width, view_height):
        rendering = ' style="image-rendering: optimizeSpeed; shape-rendering: crispEdges"'
    target.write((
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
        f'width="{width}" height="{height}" viewBox="0 0 {view_width} {view_height}" preserveAspectRatio="none">\n'
        f'  <image width="{image_width}" height="{image_height}" preserveAspectRatio="none"{transform}{rendering} '
        'xlink:href="data:image/png;base64,'
    ).encode("ascii"))
    # Only the final Base64 block may include padding.
    tail = b""
    for block in png_display_blocks(source, exif):
        block = tail + block
        end = len(block) - len(block) % 3
        target.write(base64.b64encode(block[:end]))
        tail = block[end:]
    target.write(base64.b64encode(tail) + b'" />\n</svg>\n')


def raster_rgba(image: Image.Image) -> Image.Image:
    """Convert 16-bit grayscale samples to 8-bit without clipping midtones."""
    if image.mode not in GRAY16_MODES:
        return image.convert("RGBA")
    with image.convert("I") as samples, samples.point(lambda value: value / 257) as scaled:
        with scaled.convert("L") as grayscale:
            rgba = grayscale.convert("RGBA")
        transparent = image.info.get("transparency")
        if isinstance(transparent, int):
            # Compare before reducing sample depth, so nearby tones stay opaque.
            mask = bytes(0 if sample == transparent else 255 for (sample,) in struct.iter_unpack("=i", samples.tobytes()))
            with Image.frombytes("L", image.size, mask) as alpha:
                rgba.putalpha(alpha)
    return rgba


def srgb_rgba(image: Image.Image, *, profile: bytes | None = None) -> Image.Image:
    profile = profile or image.info.get("icc_profile")
    if not profile:
        return raster_rgba(image)
    source_profile = ImageCms.ImageCmsProfile(BytesIO(profile))
    target_profile = ImageCms.createProfile("sRGB")
    if image.mode == "CMYK":
        # The color transform has no source alpha channel to copy.
        with ImageCms.profileToProfile(image, source_profile, target_profile, outputMode="RGB") as rgb:
            return rgb.convert("RGBA")
    with raster_rgba(image) as rgba:
        color_mode = "L" if source_profile.profile.xcolor_space.strip() == "GRAY" else "RGB"
        with rgba.convert(color_mode) as colors:
            with ImageCms.profileToProfile(colors, source_profile, target_profile, outputMode="RGB") as rgb:
                with rgba.getchannel("A") as alpha:
                    rgb.putalpha(alpha)
                return rgb.copy()


def write_traced_svg(
    target: BinaryIO, image: Image.Image, size: tuple[int, int], mode: str,
) -> None:
    if size[0] * size[1] > MAX_TRACE_PIXELS:
        raise ValueError(tr("Vektörleştirme en fazla 8 milyon piksel işler. Ölçüleri küçültün veya Birebir modunu seçin."))
    with tempfile.TemporaryDirectory(prefix=".formatlas-svg-", dir=Path(target.name).parent) as directory:
        trace_input = Path(directory) / "input.png"
        trace_output = Path(directory) / "output.svg"
        # SVG paths use sRGB colors. Convert an embedded profile before tracing.
        with srgb_rgba(image) as rgba:
            if size != rgba.size:
                with rgba.resize(size, Image.Resampling.LANCZOS) as resized:
                    resized.save(trace_input, format="PNG", compress_level=1)
            else:
                rgba.save(trace_input, format="PNG", compress_level=1)

        command = [sys.executable]
        if not getattr(sys, "frozen", False):
            command.append(str(Path(__file__).resolve()))
        command.extend([TRACE_WORKER_FLAG, mode, str(trace_input), str(trace_output)])
        # VTracer's native call holds the GIL. A child process keeps Qt responsive.
        try:
            subprocess.run(command, check=True, timeout=120, stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except subprocess.TimeoutExpired as error:
            raise ValueError(tr("Vektörleştirme zaman sınırına ulaştı. Daha küçük ölçülerle tekrar deneyin.")) from error
        except subprocess.CalledProcessError as error:
            raise ValueError(tr("SVG yolları oluşturulamadı. Birebir modunu veya daha küçük ölçüleri deneyin.")) from error
        with trace_output.open("rb") as result:
            shutil.copyfileobj(result, target)


def trace_worker(mode: str, source: str, destination: str) -> int:
    import vtracer

    with Image.open(source, formats=("PNG",)) as image:
        width, height = image.size
        if mode == "mono":
            # Use white for the background before thresholding, including transparent pixels.
            with Image.new("RGB", image.size, "white") as white:
                white.paste(image, mask=image.getchannel("A"))
                with ImageOps.grayscale(white) as grayscale, BytesIO() as prepared:
                    grayscale.save(prepared, format="PNG", compress_level=1)
                    data = prepared.getvalue()
        else:
            data = Path(source).read_bytes()
    # The pinned wheel's keyword handling can crash on CPython 3.14.
    # Spline fitting can collapse thin silhouettes, including one-pixel logos with a border.
    shape = "none" if min(width, height) <= 3 else "spline"
    svg = vtracer.convert_raw_image_to_svg(
        data, "png", "binary" if mode == "mono" else "color", "stacked", shape,
        1, 8, 8, None, None, None, None, 4,
    )
    svg = svg.replace("<svg ", f'<svg viewBox="0 0 {width} {height}" ', 1)
    Path(destination).write_text(svg, encoding="utf-8")
    return 0


if __name__ == "__main__" and len(sys.argv) == 5 and sys.argv[1] == TRACE_WORKER_FLAG:
    raise SystemExit(trace_worker(*sys.argv[2:]))
