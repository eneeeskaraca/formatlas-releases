"""Filter options shared by the desktop controls and FFmpeg editor."""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from .i18n import N_, tr


EDITABLE_OPERATIONS = frozenset({"convert", "trim"})
MOTION_FILE = "motion.trf"
_ROTATIONS = {90: ("transpose=clock",), 180: ("hflip", "vflip"), 270: ("transpose=cclock",)}
COLOR_STYLES = {"original": N_("Orijinal"), "grayscale": N_("Siyah beyaz"), "sepia": N_("Sepya"), "negative": N_("Negatif")}


@dataclass(frozen=True)
class VideoColorOptions:
    style: str = "original"
    brightness: float = 0
    contrast: float = 1
    saturation: float = 1
    gamma: float = 1
    sharpness: float = 0

    def __post_init__(self):
        if self.style not in COLOR_STYLES:
            raise ValueError(tr("Geçerli bir renk filtresi seçin."))
        if not (
            -1 <= self.brightness <= 1 and 0 <= self.contrast <= 3 and 0 <= self.saturation <= 3
            and 0.1 <= self.gamma <= 4 and 0 <= self.sharpness <= 1.5
        ):
            raise ValueError(tr("Renk veya keskinlik ayarı desteklenen aralığın dışında."))

    def filters(self) -> list[str]:
        filters = []
        if self.brightness or self.contrast != 1 or self.gamma != 1:
            normalized = "(clipval-minval)/(maxval-minval)"
            adjusted_gamma = f"pow({normalized},{1 / self.gamma:.9g})"
            adjusted_luma = f"({adjusted_gamma}-0.5)*{self.contrast:.9g}+0.5+({self.brightness:.9g})"
            filters.append(f"lutyuv=y='clip(minval+(maxval-minval)*({adjusted_luma}),minval,maxval)'")
        saturation = 0 if self.style == "grayscale" else self.saturation
        if saturation != 1:
            filters.append(f"hue=s={saturation:.9g}")
        if self.style == "sepia":
            filters.append("colorchannelmixer=rr=.393:rg=.769:rb=.189:gr=.349:gg=.686:gb=.168:br=.272:bg=.534:bb=.131")
        elif self.style == "negative":
            filters.append("negate")
        if self.sharpness:
            filters.append(f"unsharp=luma_msize_x=5:luma_msize_y=5:luma_amount={self.sharpness:.4g}:chroma_amount=0")
        return filters


@dataclass(frozen=True)
class EditOptions:
    speed: float = 1.0
    stabilization: int = 0
    video_denoise: int = 0
    audio_denoise: int = 0
    rotate: int = 0
    flip_horizontal: bool = False
    flip_vertical: bool = False
    fade_in: float = 0
    fade_out: float = 0
    echo: bool = False
    reverse: bool = False
    color: VideoColorOptions = field(default_factory=VideoColorOptions)

    def __post_init__(self):
        if not 0.25 <= self.speed <= 4:
            raise ValueError(tr("Oynatma hızı 0,25× ile 4× arasında olmalı."))
        if any(level not in (0, 1, 2, 3) for level in (self.stabilization, self.video_denoise, self.audio_denoise)):
            raise ValueError(tr("Gürültü azaltma ve sarsıntı giderme seviyesi 0 ile 3 arasında olmalı."))
        if self.rotate not in (0, 90, 180, 270):
            raise ValueError(tr("Geçerli bir döndürme açısı seçin."))
        if any(not 0 <= fade <= 3600 for fade in (self.fade_in, self.fade_out)):
            raise ValueError(tr("Geçiş süresi 0 ile 3600 saniye arasında olmalı."))

    @property
    def detection_filter(self) -> str:
        shakiness = (3, 5, 8)[self.stabilization - 1]
        return f"vidstabdetect=shakiness={shakiness}:accuracy=15:result={MOTION_FILE}"

    def video_chain(self, length: float, clip: float | None = None) -> list[str]:
        filters = [f"trim=duration={clip:.9g}", "setpts=PTS-STARTPTS"] if clip is not None else []
        if self.stabilization:
            smoothing = (7, 15, 30)[self.stabilization - 1]
            filters.append(f"vidstabtransform=input={MOTION_FILE}:smoothing={smoothing}:optzoom=2:interpol=bicubic")
        filters.extend(_ROTATIONS.get(self.rotate, ()))
        if self.flip_horizontal:
            filters.append("hflip")
        if self.flip_vertical:
            filters.append("vflip")
        if self.video_denoise:
            luma = (2, 4, 6)[self.video_denoise - 1]
            filters.append(f"hqdn3d={luma}")
        filters.extend(self.color.filters())
        if self.speed != 1:
            filters.append(f"setpts=(PTS-STARTPTS)/{self.speed:.9g}")
        return filters + self._fades("fade", length)

    def audio_chain(self, length: float, clip: float | None = None) -> list[str]:
        filters = [f"atrim=duration={clip:.9g}", "asetpts=PTS-STARTPTS"] if clip is not None else []
        if self.audio_denoise:
            reduction = (6, 12, 20)[self.audio_denoise - 1]
            filters.append(f"afftdn=nr={reduction}:tn=1")
        if self.speed != 1:
            steps = max(1, math.ceil(abs(math.log2(self.speed))))
            filters.extend([f"atempo={self.speed ** (1 / steps):.12g}"] * steps)
        if self.echo:
            filters.append("aecho=0.8:0.85:100:0.3")
        return filters + self._fades("afade", length)

    def _fades(self, filter_name: str, length: float) -> list[str]:
        filters = []
        if self.fade_in:
            duration = min(self.fade_in, length) if length else self.fade_in
            filters.append(f"{filter_name}=t=in:st=0:d={duration:.9g}")
        if self.fade_out:
            duration = min(self.fade_out, length)
            filters.append(f"{filter_name}=t=out:st={length - duration:.9g}:d={duration:.9g}")
        return filters
