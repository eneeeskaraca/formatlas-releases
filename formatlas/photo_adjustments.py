"""Optional color and tone corrections for raster images."""

from dataclasses import dataclass

from PIL import Image, ImageEnhance

from .i18n import tr


@dataclass(frozen=True)
class PhotoAdjustments:
    auto_tone: bool = False
    brightness: float = 1
    contrast: float = 1
    saturation: float = 1
    gamma: float = 1
    sharpness: float = 1

    def __post_init__(self):
        if not (
            all(0 <= value <= 3 for value in (self.brightness, self.contrast, self.saturation, self.sharpness))
            and 0.1 <= self.gamma <= 4
        ):
            raise ValueError(tr("Görsel iyileştirme ayarı desteklenen aralığın dışında."))


def tone_curve(image: Image.Image) -> tuple[int, ...]:
    with image.convert("RGBA") as rgba, rgba.getchannel("A") as mask, rgba.convert("L") as luminance:
        histogram = luminance.histogram(mask=mask)
    limit = sum(histogram) * 0.005
    bounds = []
    for levels in (range(256), range(255, -1, -1)):
        remaining = limit
        for level in levels:
            remaining -= histogram[level]
            if remaining < 0:
                bounds.append(level)
                break
    if len(bounds) != 2 or bounds[1] - bounds[0] < 16:
        return tuple(range(256))
    lowest, highest = bounds
    return tuple(max(0, min(255, round((value - lowest) * 255 / (highest - lowest)))) for value in range(256))


def adjust_photo(
    image: Image.Image, options: PhotoAdjustments, curve: tuple[int, ...] | None = None,
) -> Image.Image:
    if options == PhotoAdjustments():
        return image.copy()
    adjusted = image.convert("RGB")
    try:
        if options.auto_tone:
            toned = adjusted.point((curve if curve is not None else tone_curve(image)) * 3)
            adjusted.close()
            adjusted = toned
        for enhancement, amount in (
            (ImageEnhance.Brightness, options.brightness), (ImageEnhance.Contrast, options.contrast),
            (ImageEnhance.Color, options.saturation), (ImageEnhance.Sharpness, options.sharpness),
        ):
            if amount != 1:
                changed = enhancement(adjusted).enhance(amount)
                adjusted.close()
                adjusted = changed
        if options.gamma != 1:
            lut = [round(255 * (index / 255) ** (1 / options.gamma)) for index in range(256)]
            changed = adjusted.point(lut * 3)
            adjusted.close()
            adjusted = changed
        if "A" in image.getbands() or "transparency" in image.info:
            with image.convert("RGBA") as rgba, rgba.getchannel("A") as alpha:
                adjusted.putalpha(alpha)
        return adjusted
    except Exception:
        adjusted.close()
        raise
