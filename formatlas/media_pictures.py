"""Options and local image preparation for video frame and slideshow tools."""

from __future__ import annotations

import math
import warnings
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from typing import Callable

from PIL import Image, ImageCms, ImageDraw, ImageFont, ImageOps

from .converter import SUPPORTED_EXTENSIONS, open_raster
from .i18n import tr


FRAME_FORMATS = {
    "png": ("-c:v", "png", "-compression_level", "6"),
    "jpg": ("-c:v", "mjpeg"),
    "jpeg": ("-c:v", "mjpeg"),
    "webp": ("-c:v", "libwebp", "-lossless", "1"),
    "bmp": ("-c:v", "bmp"),
    "tiff": ("-c:v", "tiff", "-compression_algo", "deflate"),
}
PICTURE_INPUTS = frozenset(extension[1:] for extension in SUPPORTED_EXTENSIONS)


def is_join_picture(path: Path) -> bool:
    suffix = path.suffix.lower().lstrip(".")
    return suffix != "gif" and suffix in PICTURE_INPUTS


@dataclass(frozen=True)
class FrameExportOptions:
    mode: str = "single"
    start: float = 0
    end: float | None = None
    interval: float = 1
    quality: int = 94

    def __post_init__(self):
        if self.mode not in ("single", "interval", "all"):
            raise ValueError(tr("Kare dışa aktarma yöntemini seçin."))
        if not math.isfinite(self.start) or self.start < 0:
            raise ValueError(tr("Başlangıç zamanı sıfır veya daha büyük olmalı."))
        if self.end is not None and (not math.isfinite(self.end) or self.end <= self.start):
            raise ValueError(tr("Bitiş zamanı başlangıçtan büyük olmalı."))
        if not 0.01 <= self.interval <= 3600:
            raise ValueError(tr("Kare aralığı 0,01 ile 3600 saniye arasında olmalı."))
        if not 1 <= self.quality <= 100:
            raise ValueError(tr("JPEG kalitesi 1 ile 100 arasında olmalı."))


@dataclass(frozen=True)
class PictureVideoOptions:
    seconds: float = 1
    soundtrack: Path | None = None

    def __post_init__(self):
        if self.seconds != 0 and not 0.01 <= self.seconds <= 3600:
            raise ValueError(tr("Görsel başına süre 0,01 ile 3600 saniye arasında olmalı."))


@dataclass(frozen=True)
class IntroOptions:
    title: str = ""
    author: str = ""
    duration: float = 2.5

    def __post_init__(self):
        if not (self.title.strip() or self.author.strip()):
            raise ValueError(tr("Giriş kartı için başlık veya hazırlayan adı girin."))
        if not 0.1 <= self.duration <= 3600:
            raise ValueError(tr("Giriş süresi 0,1 ile 3600 saniye arasında olmalı."))


def _wrap_title(text: str, font, width: int) -> str:
    lines = []
    for paragraph in text.strip().splitlines():
        line = ""
        for word in paragraph.split():
            joined = f"{line} {word}" if line else word
            if font.getlength(joined) <= width:
                line = joined
                continue
            if line:
                lines.append(line)
            line = ""
            for letter in word:
                if line and font.getlength(line + letter) > width:
                    lines.append(line)
                    line = ""
                line += letter
        lines.append(line)
    return "\n".join(lines)


def stage_intro(options: IntroOptions, output: Path, size: tuple[int, int]) -> None:
    width, height = size
    font_path = Path(__file__).resolve().parent / "assets/Inter.ttf"
    background = "#172334"
    texts = [(options.title, 1, "#f5f8fc"), (options.author, .63, "#b8c9db")]
    with Image.new("RGB", size, background) as canvas:
        draw = ImageDraw.Draw(canvas)
        for main in range(max(6, min(384, round(height * .115))), 5, -1):
            blocks = []
            gap = max(2, main // 4)
            for text, scale, color in texts:
                if not text.strip():
                    continue
                font = ImageFont.truetype(str(font_path), max(5, round(main * scale)))
                wrapped = _wrap_title(text, font, round(width * .84))
                box = draw.multiline_textbbox((0, 0), wrapped, font=font, spacing=gap, align="center")
                blocks.append((wrapped, font, color, box))
            used = sum(box[3] - box[1] for *_, box in blocks) + gap * (len(blocks) - 1)
            if used <= height * .8 and all(box[2] - box[0] <= width * .9 for *_, box in blocks):
                break
        else:
            raise ValueError(tr("Giriş yazısı video boyutuna sığmıyor. Metni kısaltın veya daha geniş bir video kullanın."))
        top = (height - used) / 2
        for wrapped, font, color, box in blocks:
            x = (width - (box[2] - box[0])) / 2 - box[0]
            draw.multiline_text((x, top - box[1]), wrapped, font=font, fill=color, spacing=gap, align="center")
            top += box[3] - box[1] + gap
        canvas.save(output, format="PNG", compress_level=2)


def stage_pictures(
    paths: list[Path], folder: Path, bounds: tuple[int, int],
    progress: Callable[[float], None], cancelled: Callable[[], bool], *,
    canvas_size: tuple[int, int] | None = None, frame_mode: str = "fit",
) -> tuple[int, int] | None:
    srgb = ImageCms.createProfile("sRGB")
    background = "white" if frame_mode == "pad-white" else "black"
    for index, source in enumerate(paths):
        if cancelled():
            return None
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("error", Image.DecompressionBombWarning)
                with open_raster(source) as original, ImageOps.exif_transpose(original) as oriented:
                    if canvas_size is None:
                        scale = min(1, bounds[0] / oriented.width, bounds[1] / oriented.height)
                        fitted = [max(1, int(side * scale)) for side in oriented.size]
                        canvas_size = tuple(max(2, side - side % 2) for side in fitted)
                    with oriented.convert("RGBA") as rgba:
                        # Convert tagged colors before stripping metadata and compositing for video.
                        profile = oriented.info.get("icc_profile")
                        if profile:
                            try:
                                incoming = ImageCms.ImageCmsProfile(BytesIO(profile))
                                if oriented.mode == "CMYK":
                                    with ImageCms.profileToProfile(oriented, incoming, srgb, outputMode="RGB") as rgb:
                                        rgba.paste(rgb)
                                else:
                                    ImageCms.profileToProfile(rgba, incoming, srgb, inPlace=True)
                            except (ImageCms.PyCMSError, OSError, ValueError):
                                pass
                        if frame_mode == "crop":
                            fitted = ImageOps.fit(rgba, canvas_size, Image.Resampling.LANCZOS)
                        else:
                            scale = min(canvas_size[0] / rgba.width, canvas_size[1] / rgba.height)
                            size = canvas_size if frame_mode == "stretch" else tuple(max(1, round(side * scale)) for side in rgba.size)
                            fitted = rgba.resize(size, Image.Resampling.LANCZOS, reducing_gap=3.0)
                        with fitted, Image.new("RGB", canvas_size, background) as canvas:
                            offset = ((canvas.width - fitted.width) // 2, (canvas.height - fitted.height) // 2)
                            canvas.paste(fitted, offset, fitted)
                            canvas.save(folder / f"slide-{index:08d}.png", format="PNG", compress_level=2)
        except (OSError, ValueError, Image.DecompressionBombError, Image.DecompressionBombWarning) as error:
            raise ValueError(tr("{name} video için hazırlanamadı. {error}", name=source.name, error=error)) from error
        progress((index + 1) / len(paths))
    return canvas_size
