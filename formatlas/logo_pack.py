"""Prepare a PNG logo and export the selected assets together."""

import math
import tempfile
from collections.abc import Set
from pathlib import Path
from statistics import median
from xml.dom import minidom
from zipfile import ZIP_DEFLATED, ZipFile

from PIL import Image, ImageChops, ImageFilter, ImageOps, ImageStat

from .converter import _publish, icon_frame, write_ico
from .i18n import N_, tr
from .svg import MAX_TRACE_PIXELS, srgb_rgba, write_traced_svg

LOGO_FORMATS = {
    "svg": N_("Vektör SVG"),
    "png": N_("Saydam PNG"),
    "favicon": N_("Favicon PNG · 16 ve 32 px"),
    "ico": N_("Windows ICO · 7 boyut"),
}
FAVICON_EDGES = (16, 32)
BACKGROUND_TOLERANCE = 18


def _recover_soft_edges(logo, rgb, background, foreground, matte) -> bool:
    # A near-solid logo lets us recover the coverage of antialiased edge pixels.
    with foreground.filter(ImageFilter.MinFilter(5)) as core:
        if core.getbbox() is None:
            return False
        ink = tuple(ImageStat.Stat(rgb, core).median)
        axis = max(range(3), key=lambda channel: abs(ink[channel] - matte[channel]))
        contrast = ink[axis] - matte[axis]
        if abs(contrast) <= BACKGROUND_TOLERANCE:
            return False
        with rgb.getchannel(axis) as channel:
            with channel.point(lambda value: min(255, max(0, round(255 * (value - matte[axis]) / contrast)))) as opacity:
                with ImageChops.multiply(opacity, foreground) as outline:
                    with ImageChops.subtract(core, outline) as missing:
                        soft_core_pixels = sum(missing.histogram()[27:])
                        if soft_core_pixels > core.histogram()[255] // 1000:
                            return False
                    with Image.new("RGB", logo.size, ink) as fill, Image.composite(fill, background, outline) as rebuilt:
                        with ImageChops.difference(rgb, rebuilt) as residual:
                            if max(high for _, high in residual.getextrema()) > 2 * BACKGROUND_TOLERANCE:
                                return False
                        with ImageChops.invert(core) as outside_core:
                            logo.paste(fill, mask=outside_core)
                    with ImageChops.lighter(outline, core) as alpha:
                        logo.putalpha(alpha)
    return True


def _remove_flat_background(logo: Image.Image) -> None:
    # Require an even border. Keep photographs and artwork that reach the edges intact.
    width, height = logo.size
    points = ((0, 0), (width - 1, 0), (0, height - 1), (width - 1, height - 1))
    corners = [logo.getpixel(point)[:3] for point in points]
    color = tuple(round(median(channel)) for channel in zip(*corners))
    with logo.convert("RGB") as rgb, Image.new("RGB", logo.size, color) as background:
        with ImageChops.difference(rgb, background) as distance:
            red, green, blue = distance.split()
        with ImageChops.lighter(red, green) as red_green:
            with ImageChops.lighter(red_green, blue) as maximum:
                edges = ((0, 0, width, 1), (0, height - 1, width, height), (0, 0, 1, height), (width - 1, 0, width, height))
                edge_distance = 0
                for edge in edges:
                    with maximum.crop(edge) as strip:
                        edge_distance = max(edge_distance, strip.getextrema()[1])
                tolerance = 0 if edge_distance == 0 else BACKGROUND_TOLERANCE
                with maximum.point(lambda value: 255 if value > tolerance else 0) as foreground:
                    bounds = foreground.getbbox()
                    if bounds is None:
                        return
                    left, top, right, bottom = bounds
                    if left == 0 or top == 0 or right == width or bottom == height:
                        return
                    if not _recover_soft_edges(logo, rgb, background, foreground, color):
                        logo.putalpha(foreground)


def prepare_logo(source: Path, *, remove_background: bool) -> Image.Image:
    if source.suffix.casefold() != ".png":
        raise ValueError(tr("Logo Paketi için bir PNG dosyası seçin."))
    with Image.open(source, formats=("PNG",)) as original:
        if getattr(original, "is_animated", False):
            raise ValueError(tr("Logo Paketi için tek kareli bir PNG seçin."))
        with ImageOps.exif_transpose(original) as oriented, srgb_rgba(oriented) as logo:
            with logo.getchannel("A") as alpha:
                if remove_background and alpha.getextrema() == (255, 255):
                    _remove_flat_background(logo)
            bounds = logo.getbbox()
            if bounds is None:
                raise ValueError(tr("PNG tamamen saydam. Görünür bir logo seçin."))
            result = logo.crop(bounds)
    result.info.clear()
    return result


def _write_logo_svg(logo: Image.Image, svg: Path) -> None:
    if logo.size == (1, 1):
        red, green, blue, opacity = logo.getpixel((0, 0))
        svg.write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" width="1" height="1" viewBox="0 0 1 1">'
            f'<rect width="1" height="1" fill="#{red:02x}{green:02x}{blue:02x}" fill-opacity="{opacity / 255:.6f}"/>'
            '</svg>\n', encoding="utf-8",
        )
        return

    scale = min(1, math.sqrt(MAX_TRACE_PIXELS / ((logo.width + 2) * (logo.height + 2))))
    width, height = (max(1, math.floor(side * scale)) for side in logo.size)
    if width >= height:
        width = min(width, MAX_TRACE_PIXELS // (height + 2) - 2)
    else:
        height = min(height, MAX_TRACE_PIXELS // (width + 2) - 2)
    # The transparent border lets the tracer recognize holes even when the cropped logo fills its edges.
    with logo.resize((width, height), Image.Resampling.LANCZOS, reducing_gap=3.0) as fitted:
        with fitted.getchannel("A") as alpha:
            cutoff = max(1, (alpha.getextrema()[1] + 1) // 2)
            with alpha.point(lambda value: 255 if value >= cutoff else 0) as contour:
                fitted.putalpha(contour)
        with Image.new("RGBA", (width + 2, height + 2)) as padded:
            padded.paste(fitted, (1, 1))
            with svg.open("wb") as output:
                write_traced_svg(output, padded, padded.size, "color")
    with minidom.parse(str(svg)) as document:
        root = document.documentElement
        root.setAttribute("width", str(width))
        root.setAttribute("height", str(height))
        root.setAttribute("viewBox", f"1 1 {width} {height}")
        svg.write_bytes(document.toxml(encoding="utf-8"))


def export_logo_pack(
    logo: Image.Image, source: Path, destination: Path | None, formats: Set[str],
) -> Path:
    if not formats or not formats <= LOGO_FORMATS.keys():
        raise ValueError(tr("Paket için geçerli bir çıktı biçimi seçin."))
    root = destination if destination is not None else source.parent / "Formatlas"
    root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root, prefix=".formatlas-logo-") as temporary:
        stage = Path(temporary)
        files = []
        if "svg" in formats:
            svg = stage / "logo.svg"
            _write_logo_svg(logo, svg)
            files.append(svg)
        if "png" in formats:
            png = stage / "logo.png"
            logo.save(png)
            files.append(png)
        if "favicon" in formats:
            for edge in FAVICON_EDGES:
                favicon = stage / f"favicon-{edge}.png"
                with icon_frame(logo, edge) as frame:
                    frame.save(favicon)
                files.append(favicon)
        if "ico" in formats:
            ico = stage / "logo.ico"
            with ico.open("wb") as output:
                write_ico(logo, output)
            files.append(ico)
        archive = stage / "output.zip"
        with ZipFile(archive, "w", compression=ZIP_DEFLATED) as package:
            for file in files:
                package.write(file, file.name)
        return _publish(archive, root, tr("{stem}-logo-paketi", stem=source.stem), ".zip")
