"""Local watermark and subtitle options for video conversions."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageOps

from .i18n import N_, tr
from .media_encoding import AUDIO_CHANNEL_LAYOUTS, EncodingOptions, gif_palette, video_filters

WATERMARK_POSITIONS = {
    "bottom-right": N_("Sağ alt"), "bottom-left": N_("Sol alt"), "top-right": N_("Sağ üst"),
    "top-left": N_("Sol üst"), "center": N_("Orta"),
}
WATERMARK_EXTENSIONS = frozenset({".png", ".jpg", ".jpeg", ".bmp", ".webp", ".tiff", ".tif", ".tga"})
SUBTITLE_FORMATS = {".srt": "srt", ".ass": "ass", ".ssa": "ass", ".vtt": "webvtt"}
SUBTITLE_ENCODERS = {"mp4": "mov_text", "mov": "mov_text", "mkv": "srt", "webm": "webvtt"}
AREA_EFFECTS = frozenset({"delogo", "blur"})
MUSIC_OPERATIONS = frozenset({"convert", "trim"})
Rectangle = tuple[int, int, int, int]
_RGB_COLOR = re.compile(r"#[0-9A-Fa-f]{6}\Z")


@dataclass(frozen=True)
class WatermarkOptions:
    source: Path
    position: str = "bottom-right"
    width_percent: int = 20
    opacity: int = 100
    inset: int = 12
    offset: tuple[float, float] | None = None

    def __post_init__(self):
        if self.source.suffix.lower() not in WATERMARK_EXTENSIONS or not self.source.is_file():
            raise ValueError(tr("Filigran için desteklenen bir görsel seçin."))
        if self.position not in WATERMARK_POSITIONS:
            raise ValueError(tr("Geçerli bir filigran konumu seçin."))
        if not 1 <= self.width_percent <= 100 or not 1 <= self.opacity <= 100 or not 0 <= self.inset <= 4096:
            raise ValueError(tr("Filigran genişliği ve saydamlık %1–100, kenar boşluğu 0–4096 px arasında olmalı."))
        if self.offset is not None and (len(self.offset) != 2 or not all(0 <= value <= 1 for value in self.offset)):
            raise ValueError(tr("Filigranın özel konumu her yönde %0 ile %100 arasında olmalı."))


@dataclass(frozen=True)
class MusicOptions:
    source: Path
    volume: float = 0.25
    mix_with_source: bool = True
    repeat: bool = False
    random_folder: bool = False

    def __post_init__(self):
        source = self.source.expanduser()
        if self.random_folder:
            if not source.is_dir():
                raise ValueError(tr("Arka plan müziği için bir klasör seçin."))
        elif not source.is_file():
            raise ValueError(tr("Arka plan için bir ses dosyası seçin."))
        if not 0 <= self.volume <= 5:
            raise ValueError(tr("Arka plan sesi %0 ile %500 arasında olmalı."))


@dataclass(frozen=True)
class SubtitleOptions:
    source: Path | None = None
    stream_index: int = 0
    burn: bool = True
    font_size: int | None = None
    color: str | None = None
    outline_color: str | None = None
    outline_size: float | None = None

    def __post_init__(self):
        if self.source is not None and (self.source.suffix.lower() not in SUBTITLE_FORMATS or not self.source.is_file()):
            raise ValueError(tr("SRT, ASS, SSA veya VTT altyazı dosyası seçin."))
        if not 0 <= self.stream_index <= 98:
            raise ValueError(tr("Altyazı kanal numarası 1–99 arasında olmalı."))
        if self.font_size is not None and (not self.burn or not 6 <= self.font_size <= 96):
            raise ValueError(tr("Görüntüye işlenen altyazının yazı boyutu 6–96 arasında olmalı."))
        if any(color is not None and (not self.burn or not _RGB_COLOR.fullmatch(color)) for color in (self.color, self.outline_color)):
            raise ValueError(tr("Görüntüye işlenen altyazı için geçerli bir renk seçin."))
        if self.outline_size is not None and (not self.burn or not 0 <= self.outline_size <= 12):
            raise ValueError(tr("Altyazı kenar kalınlığı 0 ile 12 arasında olmalı."))

    @property
    def staged_name(self) -> str:
        extension = self.source.suffix.lower() if self.source else ".ass"
        return f"subtitle{extension}"

    @property
    def style(self) -> str:
        preferences = []
        if self.font_size is not None:
            preferences.append(f"FontSize={self.font_size}")
        for key, color in (("PrimaryColour", self.color), ("OutlineColour", self.outline_color)):
            if color:
                preferences.append(f"{key}=&H00{color[5:7]}{color[3:5]}{color[1:3]}")
        if self.outline_size is not None:
            preferences.append(f"Outline={self.outline_size:g}")
        return ",".join(preferences)


def load_watermark(path: Path) -> Image.Image:
    with Image.open(path) as source, ImageOps.exif_transpose(source) as oriented:
        return oriented.convert("RGBA")


def stage_watermark(options: WatermarkOptions, path: Path) -> None:
    with load_watermark(options.source) as rgba:
        rgba.save(path, format="PNG")


def stage_subtitle(options: SubtitleOptions, path: Path) -> None:
    data = options.source.read_bytes()
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        text = data.decode("utf-16")
    else:
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = data.decode("cp1254")
    path.write_text(text, encoding="utf-8")


def watermark_graph(fmt: str, settings: EncodingOptions, options: WatermarkOptions) -> str:
    filters = ",".join(video_filters(fmt, settings))
    horizontal = "main_w-overlay_w"
    vertical = "main_h-overlay_h"
    if options.offset is not None:
        x = f"round(({horizontal})*{options.offset[0]:.9g})"
        y = f"round(({vertical})*{options.offset[1]:.9g})"
    elif options.position == "center":
        x, y = f"({horizontal})/2", f"({vertical})/2"
    else:
        x = f"min({options.inset},{horizontal})" if options.position.endswith("left") else f"max(0,{horizontal}-{options.inset})"
        y = f"min({options.inset},{vertical})" if options.position.startswith("top") else f"max(0,{vertical}-{options.inset})"
    width = options.width_percent / 100
    opacity = options.opacity / 100
    pixel_format = "yuv420p10" if settings.codec == "vvc" else "yuv420"
    graph = (
        f"[0:V:0]{filters},split[main][reference];"
        f"[1:v:0][reference]scale=w='max(1,trunc(min(rw*{width:g},rh*iw/ih)))':h='max(1,min(rh,round(ow*ih/iw)))',"
        f"format=rgba,colorchannelmixer=aa={opacity:g}[logo];"
        f"[main][logo]overlay=x='{x}':y='{y}':format={pixel_format}"
    )
    if fmt == "gif":
        return f"{graph}[marked];{gif_palette('[marked]', '[video]')}"
    return graph + "[video]"


def area_filter(operation: str, regions: tuple[Rectangle, ...], start: float, end: float | None, strength: float) -> str:
    conditions = []
    if start:
        conditions.append(f"gte(t,{start:.9g})")
    if end is not None:
        conditions.append(f"lt(t,{end:.9g})")
    active = f":enable='{'*'.join(conditions)}'" if conditions else ""
    if operation == "crop":
        x, y, width, height = regions[0]
        return f"crop={width}:{height}:{x}:{y}:exact=1"
    if operation == "delogo":
        return ",".join(f"delogo=x={x}:y={y}:w={width}:h={height}{active}" for x, y, width, height in regions)

    graph = []
    preceding = ""
    for index, (x, y, width, height) in enumerate(regions):
        graph.append(f"{preceding}split[blur_base{index}][blur_region{index}]")
        graph.append(f"[blur_region{index}]crop={width}:{height}:{x}:{y}:exact=1,gblur=sigma={strength:.4g}[blur_patch{index}]")
        preceding = f"[blur_result{index}]" if index + 1 < len(regions) else ""
        graph.append(f"[blur_base{index}][blur_patch{index}]overlay=x={x}:y={y}:format=auto{active}{preceding}")
    return ";".join(graph)


def music_filter(
    soundtrack: MusicOptions, settings: EncodingOptions, duration: float, input_index: int,
    original_streams: list[str], source_filters: list[str],
) -> tuple[str, tuple[str, ...]]:
    layout = AUDIO_CHANNEL_LAYOUTS[settings.channels or 2]
    rate = settings.sample_rate or 48_000
    align = f"aresample={rate}:async=1:first_pts=0,aformat=channel_layouts={layout}"
    finish = f"apad,atrim=duration={duration:.9g},asetpts=N/SR/TB"
    limit = "alimiter=limit=0.98:level=false:latency=true"
    background = f"[{input_index}:a:0]{align},volume={soundtrack.volume:g},{finish}"
    count = len(original_streams)
    outputs = tuple(f"[mixed_audio{i}]" for i in range(max(1, count)))
    if not original_streams:
        return f"{background},{limit}{outputs[0]}", outputs

    music_labels = "".join(f"[background{i}]" for i in range(count))
    if count > 1:
        background += f",asplit={count}"
    graph = [background + music_labels]
    filters = ",".join([*source_filters, align, f"volume={settings.volume:g}", finish])
    for index, source in enumerate(original_streams):
        graph.append(f"[{source}]{filters}[original{index}]")
        graph.append(f"[original{index}][background{index}]amix=inputs=2:normalize=0,{limit}{outputs[index]}")
    return ";".join(graph), outputs
