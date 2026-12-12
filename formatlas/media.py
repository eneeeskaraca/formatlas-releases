"""Local video and audio processing through FFmpeg."""

from __future__ import annotations

import json
import math
import os
import queue
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field, replace
from fractions import Fraction
from pathlib import Path
from random import shuffle
from threading import Thread
from typing import Callable

from PIL import Image

from .converter import ConversionError, ConversionOptions, _publish, _publish_directory, convert_image
from .i18n import N_, tr
from .local_tools import ToolCancelled, ToolError
from .media_concat import write_join_manifest
from .media_effects import (
    AREA_EFFECTS, MUSIC_OPERATIONS, SUBTITLE_ENCODERS, SUBTITLE_FORMATS, MusicOptions, Rectangle, SubtitleOptions,
    WatermarkOptions, area_filter, music_filter, stage_subtitle, stage_watermark, watermark_graph,
)
from .media_encoding import (
    AUDIO_CHANNEL_LAYOUTS, AUDIO_FORMATS, DEVICE_PROFILES, VIDEO_FORMATS, VIDEO_INPUTS, EncodingOptions, encoder_flags,
    gif_palette, replace_flags, video_filters,
)
from .media_filters import EDITABLE_OPERATIONS, MOTION_FILE, EditOptions
from .media_hls import HLS_FORMAT, HLS_SEGMENT_SECONDS, hls_input_flags, hls_output_args
from .media_pictures import (
    FRAME_FORMATS, PICTURE_INPUTS, FrameExportOptions, IntroOptions, PictureVideoOptions, is_join_picture, stage_intro, stage_pictures,
)
from .media_reverse import ReverseCancelled, ReverseError, ReversedInput, prepare_reverse
from .media_subtitle_range import clip_text_subtitles
from .media_tags import COVER_FORMATS, EDITABLE_TAGS, MATROSKA_FORMATS, TAG_FORMATS, EmbeddedCover, MediaTagOptions, embedded_covers
from .media_tracks import (
    AUDIO_SELECTION_OPERATIONS, MULTI_AUDIO_FORMATS, SUBTITLE_OUTPUTS, SUBTITLE_RETENTION_OPERATIONS,
    TEXT_SUBTITLE_CODECS, MediaTrack, TrackOptions, media_tracks,
)
from .midi import MIDI_INPUTS, MIDI_OPERATIONS, SOUND_BANKS, render_midi
from .source_separation import SEPARATION_FORMATS, separate_sources, separation_engine
MEDIA_INPUTS = VIDEO_INPUTS | {*AUDIO_FORMATS, "aif", "aiff", "alac", "eac3", "ape"}
COPY_VIDEO_FORMATS = ("mkv", "mp4", "mov", "webm", "ts", "m2ts", "mts")
COPY_AUDIO_FORMATS = ("mka", "mp3", "m4a", "wav", "flac", "ogg", "opus", "aac", "wma", "amr", "ac3", "dts", "wv")
# Native FLAC and WavPack carry sample positions and file-level totals in their bitstreams.
JOIN_COPY_FORMATS = COPY_VIDEO_FORMATS + tuple(fmt for fmt in COPY_AUDIO_FORMATS if fmt not in ("flac", "wv"))
MEDIA_OPERATIONS = {
    "convert": N_("Dönüştür"),
    "trim": N_("Kes"),
    "fasttrim": N_("Hızlı kes"),
    "split": N_("Parçalara böl"),
    "frames": N_("Videodan kare çıkar"),
    "streams": N_("Medya kanallarını ayır"),
    "tags": N_("Etiket ve kapak düzenle"),
    "cover": N_("Kapak görselini çıkar"),
    "separate": N_("Vokal ve müziği ayır"),
    "slideshow": N_("Görsellerden video oluştur"),
    "join": N_("Uç uca birleştir"),
    "mix": N_("Sesleri karıştır"),
    "mux": N_("Videoya ses ekle"),
    "crop": N_("Görüntüyü kırp"),
    "delogo": N_("Logoyu sil"),
    "blur": N_("Bölgeyi bulanıklaştır"),
    "watermark": N_("Filigran ekle"),
    "subtitles": N_("Altyazı ekle"),
    "recover": N_("Kurtarmayı dene"),
}
BATCH_OPERATIONS = frozenset({"convert", "trim", "fasttrim", "split", "frames", "streams", "tags", "cover", "separate",
                              "crop", "delogo", "blur", "watermark", "subtitles", "recover"})
_INPUT_FLAGS = ("-protocol_whitelist", "file,crypto,data", "-format_whitelist",
                "mov,mp4,m4a,3gp,3g2,mj2,matroska,webm,avi,asf,mp3,aac,wav,flac,ogg,amr,mpeg,mpegts,"
                "mpegvideo,flv,swf,rm,aiff,ac3,eac3,ape,dts,mmf,wv,gif,bink")
_HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_INVALID_PROFILE_NAME = re.compile(r'[<>:"/\\|?*\x00-\x1f\ud800-\udfff]')


class MediaError(Exception):
    """A media operation failed or its inputs are incompatible."""


class MediaCancelled(MediaError):
    """The user cancelled a media operation."""


def validate_profile_name(name: str) -> None:
    if not name or name != name.strip() or len(name) > 48 or name.endswith(".") or _INVALID_PROFILE_NAME.search(name):
        raise MediaError(tr("Dosya adında kullanılabilecek bir profil adı girin. En fazla 48 karakter kullanın."))


@dataclass(frozen=True)
class MediaInfo:
    duration: float
    video_size: tuple[int, int] | None
    has_audio: bool
    pixel_format: str | None = None
    sample_rate: int = 0
    audio_channels: int = 0
    audio_layout: str | None = None
    tracks: tuple[MediaTrack, ...] = ()
    constant_frame_rate: Fraction | None = None


@dataclass(frozen=True)
class MediaOptions:
    operation: str
    output_format: str
    output_dir: Path
    start: float = 0
    end: float | None = None
    segment: float = 60
    region: Rectangle | None = None
    encoding: EncodingOptions = field(default_factory=EncodingOptions)
    watermark: WatermarkOptions | None = None
    subtitle: SubtitleOptions | None = None
    hls_segment: float = HLS_SEGMENT_SECONDS
    output_label: str | None = None
    edits: EditOptions = field(default_factory=EditOptions)
    frames: FrameExportOptions = field(default_factory=FrameExportOptions)
    picture_video: PictureVideoOptions = field(default_factory=PictureVideoOptions)
    tracks: TrackOptions = field(default_factory=TrackOptions)
    segment_mib: float | None = None
    tags: MediaTagOptions = field(default_factory=MediaTagOptions)
    four_stems: bool = False
    additional_regions: tuple[Rectangle, ...] = ()
    blur_strength: float = 8
    music: MusicOptions | None = None
    intro: IntroOptions | None = None
    join_copy: bool = False
    join_gaps: tuple[float, ...] = ()
    mux_loop: str | None = None
    midi_soundfont: Path | None = None

    def __post_init__(self) -> None:
        if self.operation not in MEDIA_OPERATIONS:
            raise MediaError(tr("Geçersiz medya işlemi."))
        formats = media_formats(self.operation)
        if self.output_format not in formats:
            raise MediaError(tr("Bu işlem için geçerli çıktı biçimleri: {formats}.", formats=", ".join(formats)))
        if self.operation in ("frames", "streams", "tags", "cover", "separate"):
            if self.encoding != EncodingOptions():
                raise MediaError(tr("Bu işlem çıktı kodlama ayarlarını kullanmaz."))
        else:
            try:
                self.encoding.validate(self.output_format, self.operation)
            except ValueError as error:
                raise MediaError(str(error)) from error
        if self.output_format == HLS_FORMAT and not 0.1 <= self.hls_segment <= 3600:
            raise MediaError(tr("M3U8 parça süresi 0,1 ile 3600 saniye arasında olmalı."))
        if self.output_label is not None:
            validate_profile_name(self.output_label)
        if self.edits != EditOptions() and self.operation not in EDITABLE_OPERATIONS:
            raise MediaError(tr("Efektler dönüştürme ve kesme işlemlerinde kullanılabilir."))
        if (self.operation == "tags") != (self.tags != MediaTagOptions()):
            raise MediaError(tr("Etiket veya kapak değişikliklerini Etiket ve kapak düzenle işleminde seçin."))
        if self.operation == "streams" and not (self.tracks.extract_kinds or self.tracks.extract_indices):
            raise MediaError(tr("Ayırmak için en az bir medya kanalı seçin."))
        if self.four_stems and self.operation != "separate":
            raise MediaError(tr("Dört ses parçası için Vokal ve müziği ayır işlemini seçin."))
        if self.tracks.mux_keep_source_audio and self.operation != "mux":
            raise MediaError(tr("Kaynak videonun seslerini koruma ayarı Videoya ses ekle işlemiyle kullanılabilir."))
        if self.tracks.audio_number is not None or self.tracks.all_audio:
            if self.operation not in AUDIO_SELECTION_OPERATIONS or self.encoding.mute or self.edits.reverse or self.output_format == "gif":
                raise MediaError(tr("Ses parçası seçimi için sesli ve düz sırada kodlanan bir çıktı seçin."))
            if self.tracks.all_audio and (self.output_format not in MULTI_AUDIO_FORMATS or self.encoding.profile):
                raise MediaError(tr("Tüm ses parçaları için çok kanallı bir çıktı kapsayıcısı seçin. Örneğin MKV, MP4 veya MKA."))
        if self.tracks.keep_subtitles and (
            self.operation not in SUBTITLE_RETENTION_OPERATIONS or self.output_format not in SUBTITLE_OUTPUTS
            or self.encoding.profile or self.edits.reverse or self.edits.speed != 1
        ):
            raise MediaError(tr("Altyazıları korumak için uyumlu bir işlemle MKV, MP4, MOV veya WebM çıktısını seçin. Hız ve ters oynatma ayarlarını kapatın."))
        if self.operation == "watermark" and self.watermark is None:
            raise MediaError(tr("Filigran olarak kullanılacak görseli seçin."))
        if self.operation == "subtitles":
            if self.subtitle is None:
                raise MediaError(tr("Bir altyazı kaynağı seçin."))
            if not self.subtitle.burn and self.output_format not in SUBTITLE_ENCODERS:
                raise MediaError(tr("Seçilebilir altyazı için MP4, MKV, MOV veya WebM biçimini seçin."))
        if self.operation in ("trim", "fasttrim", "streams") or self.operation in AREA_EFFECTS:
            if not math.isfinite(self.start) or self.start < 0:
                raise MediaError(tr("Başlangıç zamanı sıfır veya daha büyük olmalı."))
            if (self.end is None and self.operation in ("trim", "fasttrim")) or (
                self.end is not None and (not math.isfinite(self.end) or self.end <= self.start)
            ):
                raise MediaError(tr("Bitiş zamanı başlangıç zamanından büyük olmalı."))
        if self.operation == "split" and (not math.isfinite(self.segment) or self.segment < 0.1):
            raise MediaError(tr("Parça süresi en az 0,1 saniye olmalı."))
        if self.segment_mib is not None:
            if self.operation != "split" or self.output_format == HLS_FORMAT:
                raise MediaError(tr("Boyuta göre bölmek için tek dosya üreten bir çıktı biçimi seçin."))
            if not 0.01 <= self.segment_mib <= 100_000:
                raise MediaError(tr("Parça boyutu 0,01 ile 100.000 MiB arasında olmalı."))
        if self.additional_regions and self.operation not in AREA_EFFECTS:
            raise MediaError(tr("Birden fazla bölge için logo silme veya bulanıklaştırma işlemini seçin."))
        if self.operation == "crop" or self.operation in AREA_EFFECTS:
            for region in (self.region, *self.additional_regions):
                if region is None or len(region) != 4 or min(region[:2]) < 0 or min(region[2:]) < 2:
                    raise MediaError(tr("Her bölge için sol ve üst konumu ile en az 2 px genişlik ve yükseklik girin."))
        if self.operation == "blur" and not 0.1 <= self.blur_strength <= 100:
            raise MediaError(tr("Bulanıklık yoğunluğu 0,1 ile 100 arasında olmalı."))
        if self.music is not None:
            if (self.operation not in MUSIC_OPERATIONS or self.output_format not in VIDEO_FORMATS
                    or self.output_format == "gif" or self.encoding.mute):
                raise MediaError(tr("Arka plan sesi için Dönüştür veya Kes işleminde sesli bir video biçimi seçin."))
            if not self.music.mix_with_source and (self.tracks.audio_number is not None or self.tracks.all_audio):
                raise MediaError(tr("Kaynak ses parçası seçimi için kaynak sesi arka planla karıştırmayı seçin."))
        if self.intro is not None and (self.operation != "join" or self.output_format not in VIDEO_FORMATS):
            raise MediaError(tr("Giriş kartı için Uç uca birleştir işleminde bir video biçimi seçin."))
        if self.join_copy and (self.operation != "join" or self.output_format not in JOIN_COPY_FORMATS
                               or self.encoding != EncodingOptions() or self.intro is not None):
            raise MediaError(tr("Yeniden kodlamadan birleştirmek için uyumlu bir çıktı biçimi seçin ve giriş kartını kapatın."))
        if self.join_gaps:
            if self.operation != "join" or self.output_format not in AUDIO_FORMATS or self.join_copy:
                raise MediaError(tr("Parçalar arasına sessizlik eklemek için ses biçiminde kodlayarak birleştirin."))
            if any(not 0 <= gap <= 3600 for gap in self.join_gaps):
                raise MediaError(tr("Her sessizlik aralığı 0 ile 3600 saniye arasında olmalı."))
        if self.mux_loop is not None and (self.operation != "mux" or self.mux_loop not in ("audio", "video")):
            raise MediaError(tr("Yineleme için Videoya ses ekle işleminde ses veya görüntüyü seçin."))
        if self.midi_soundfont is not None:
            if self.operation not in MIDI_OPERATIONS or self.output_format not in AUDIO_FORMATS or self.join_copy:
                raise MediaError(tr("MIDI enstrüman bankası için kodlanan bir ses çıktısı seçin."))
            bank = self.midi_soundfont.expanduser()
            if bank.suffix.lower() not in SOUND_BANKS or not bank.is_file():
                raise MediaError(tr("Bir SF2, SF3 veya DLS enstrüman bankası seçin."))


def media_formats(operation: str) -> tuple[str, ...]:
    if operation == "frames":
        return tuple(FRAME_FORMATS)
    if operation in ("streams", "tags", "cover"):
        return ("native",)
    if operation == "separate":
        return SEPARATION_FORMATS
    if operation == "mux":
        return COPY_VIDEO_FORMATS
    if operation in ("recover", "fasttrim"):
        return COPY_VIDEO_FORMATS + COPY_AUDIO_FORMATS
    if operation == "mix":
        return tuple(AUDIO_FORMATS)
    if operation in ("crop", "watermark", "subtitles", "slideshow") or operation in AREA_EFFECTS:
        return tuple(VIDEO_FORMATS)
    return tuple(VIDEO_FORMATS) + tuple(AUDIO_FORMATS)


def media_inputs(operation: str) -> frozenset[str]:
    if operation in ("join", "mux"):
        return MEDIA_INPUTS | PICTURE_INPUTS | (MIDI_INPUTS if operation == "join" else frozenset())
    if operation == "tags":
        return TAG_FORMATS
    if operation == "cover":
        return COVER_FORMATS
    if operation in MIDI_OPERATIONS:
        return MEDIA_INPUTS | MIDI_INPUTS
    return PICTURE_INPUTS if operation == "slideshow" else MEDIA_INPUTS


def media_tool(name: str) -> Path:
    suffix = ".exe" if os.name == "nt" else ""
    filename = name + suffix
    configured = os.environ.get("FORMATLAS_FFMPEG_DIR")
    if configured:
        path = Path(configured).expanduser() / filename
        if path.is_file():
            return path.resolve()
    bundled = Path(__file__).with_name("tools") / "ffmpeg" / "bin" / filename
    if bundled.is_file():
        return bundled.resolve()
    path = shutil.which(filename)
    if path:
        return Path(path).resolve()
    if os.name == "nt" and (local := os.environ.get("LOCALAPPDATA")):
        winget = Path(local) / "Microsoft" / "WinGet"
        link = winget / "Links" / filename
        if link.is_file():
            return link.resolve()
        for path in sorted((winget / "Packages").glob(f"Gyan.FFmpeg*/*/bin/{filename}"), reverse=True):
            if path.is_file():
                return path
    raise MediaError(tr("{name} bulunamadı. FFmpeg’i kurun veya FORMATLAS_FFMPEG_DIR ile klasörünü belirtin.", name=name))


def _tool_error(raw: bytes) -> str:
    lines = [line.strip() for line in raw.decode("utf-8", errors="replace").splitlines() if line.strip()]
    relevant = lines if len(lines) <= 6 else [*lines[:2], *lines[-4:]]
    return "\n".join(relevant)[:1200] or tr("FFmpeg işlem ayrıntısı vermedi.")


def _input_flags(path: Path) -> tuple[str, ...]:
    if path.suffix.lower() != f".{HLS_FORMAT}":
        return _INPUT_FLAGS
    try:
        return hls_input_flags(path)
    except (OSError, ValueError) as error:
        raise MediaError(str(error)) from error


def _inspect_media(path: Path, ffprobe: Path | None = None, *, hash_data: bool = False) -> dict:
    try:
        result = subprocess.run(
            [str(ffprobe or media_tool("ffprobe")), "-v", "error", *_input_flags(path),
             "-show_format", "-show_streams", *(["-show_data_hash", "sha256"] if hash_data else []),
             "-of", "json", str(path.resolve())],
            capture_output=True, creationflags=_HIDDEN, check=True, timeout=30,
        )
        return json.loads(result.stdout)
    except subprocess.CalledProcessError as error:
        raise MediaError(tr("{name} okunamadı.\n{detail}", name=path.name, detail=_tool_error(error.stderr))) from error
    except (OSError, subprocess.TimeoutExpired, ValueError) as error:
        raise MediaError(tr("{name} okunamadı. {error}", name=path.name, error=error)) from error


def probe(path: Path, ffprobe: Path | None = None) -> MediaInfo:
    return _media_info(_inspect_media(path, ffprobe))


def background_music_choices(
    folder: Path, count: int, *, cancelled: Callable[[], bool] = lambda: False, ffprobe: Path | None = None,
) -> tuple[Path, ...]:
    ffprobe = ffprobe or media_tool("ffprobe")
    candidates = sorted(path for path in folder.expanduser().iterdir() if path.suffix.lower()[1:] in MEDIA_INPUTS)
    shuffle(candidates)
    usable: list[Path] = []
    checked: set[Path] = set()
    for path in candidates:
        if cancelled():
            raise MediaCancelled(tr("İşlem durduruldu."))
        try:
            path = path.resolve(strict=True)
            if path in checked or not path.is_file() or path.suffix.lower()[1:] not in MEDIA_INPUTS:
                continue
            checked.add(path)
            if probe(path, ffprobe).has_audio:
                usable.append(path)
        except (MediaError, OSError):
            continue
        if len(usable) == count:
            break
    if cancelled():
        raise MediaCancelled(tr("İşlem durduruldu."))
    if not usable:
        raise MediaError(tr("{folder} klasöründe ses kanalı bulunan desteklenen bir dosya bulunamadı.", folder=folder.name))
    return tuple(usable[index % len(usable)] for index in range(count))


def _media_info(details: dict) -> MediaInfo:
    streams = details.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"
                  and not s.get("disposition", {}).get("attached_pic")), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), {})
    size = None
    constant_rate = None
    if video and video.get("width", 0) > 0 and video.get("height", 0) > 0:
        size = (video["width"], video["height"])
        rotation = next((s["rotation"] for s in video.get("side_data_list", []) if "rotation" in s), 0)
        if abs(rotation) % 180 == 90:
            size = size[::-1]
        try:
            rate = Fraction(video.get("avg_frame_rate", "0"))
            if 0 < rate <= 1000 and rate == Fraction(video.get("r_frame_rate", "0")):
                constant_rate = rate
        except (ValueError, ZeroDivisionError):
            pass
    try:
        duration = float(details.get("format", {}).get("duration", 0))
    except (TypeError, ValueError):
        duration = 0
    try:
        sample_rate = int(audio.get("sample_rate") or 0)
        channels = int(audio.get("channels") or 0)
    except (TypeError, ValueError):
        sample_rate = channels = 0
    return MediaInfo(duration if math.isfinite(duration) and duration > 0 else 0,
                     size, bool(audio), video.get("pix_fmt") if video else None,
                     sample_rate, channels, audio.get("channel_layout"), media_tracks(streams), constant_rate)


def _source_args(path: Path, start: float = 0, recover: bool = False, *, duration: float | None = None) -> list[str]:
    args = list(_input_flags(path))
    if start:
        args += ["-ss", f"{start:.6f}"]
    if duration is not None:
        args += ["-t", f"{duration:.9g}"]
    if recover:
        args += ["-fflags", "+genpts+discardcorrupt", "-err_detect", "ignore_err"]
    return [*args, "-i", str(path)]


def play_media(source: Path) -> None:
    subprocess.Popen([str(media_tool("ffplay")), "-hide_banner", "-loglevel", "error",
                      *_input_flags(source), "-autoexit", str(source.resolve())])


def _encode_args(
    output_format: str, filter_name: str = "", settings: EncodingOptions = EncodingOptions(), *, final_filter: str = "",
    audio_filters: tuple[str, ...] = (), audio_index: int = 0, tracks: TrackOptions = TrackOptions(),
    mixed_audio: tuple[str, tuple[str, ...]] | None = None,
) -> list[str]:
    flags = encoder_flags(output_format, replace(settings, volume=1.0) if audio_filters or mixed_audio else settings)
    if audio_filters:
        filters = list(audio_filters)
        if settings.volume != 1:
            filters.append(f"volume={settings.volume:g}")
        flags.extend(("-af", ",".join(filters)))
    audio_source = tracks.audio_map(audio_index)
    if output_format in AUDIO_FORMATS:
        return ["-map", audio_source, "-vn", *flags]
    filters = video_filters(output_format, settings, filter_name)
    if final_filter:
        filters.append(final_filter)
    filter_chain = ",".join(filters)
    if output_format == "gif":
        graph = f"[0:V:0]{filter_chain}[video];{gif_palette('[video]', '[gif]')}"
        return ["-filter_complex", graph, "-map", "[gif]", *flags]
    if mixed_audio is not None:
        graph, streams = mixed_audio
        return ["-filter_complex", graph, "-map", "0:V:0", *(arg for item in streams for arg in ("-map", item)),
                "-vf", filter_chain, *flags]
    return ["-map", "0:V:0", "-map", f"{audio_source}?", "-vf", filter_chain, *flags]


def _edited_args(
    source: Path, info: MediaInfo, options: MediaOptions, clip: float | None, *,
    reversed_input: ReversedInput | None = None,
) -> tuple[list[str], float]:
    fmt, edits = options.output_format, options.edits
    input_duration = reversed_input.duration if reversed_input else info.duration if clip is None else clip
    duration = input_duration / edits.speed
    if edits.fade_out and not duration:
        raise MediaError(tr("Kapanış geçişi için kaynağın süresi okunabilmeli."))
    start = options.start if clip is not None else 0
    args = list(reversed_input.args) if reversed_input else _source_args(source, start, duration=clip)
    video = ",".join(edits.video_chain(duration, clip)) if fmt in VIDEO_FORMATS else ""
    audio = edits.audio_chain(duration, clip) if info.has_audio and fmt != "gif" and not options.encoding.mute else []
    mixed_audio = None
    if options.music:
        if not duration:
            raise MediaError(tr("Arka plan sesi eklemek için videonun süresi okunabilmeli."))
        audio_input = reversed_input.audio_index if reversed_input else 0
        inputs = 1 + audio_input
        original = []
        if info.has_audio and options.music.mix_with_source:
            number = options.tracks.audio_number or 1
            original = [f"{audio_input}:a:{track.ordinal - 1}" for track in info.tracks if track.kind == "audio"
                        and (options.tracks.all_audio or track.ordinal == number)]
        if options.music.repeat:
            args.extend(("-stream_loop", "-1"))
        args.extend(_source_args(options.music.source.expanduser().resolve()))
        mixed_audio = music_filter(options.music, options.encoding, duration, inputs, original, audio)
        audio = []
    args.extend(_encode_args(fmt, video, options.encoding, audio_filters=tuple(audio),
                             audio_index=reversed_input.audio_index if reversed_input else 0, tracks=options.tracks,
                             mixed_audio=mixed_audio))
    if (reversed_input and fmt in ("mp4", "mkv", "mov", "webm") and not options.encoding.frame_rate
            and not options.encoding.profile and not options.encoding.hardware):
        args.extend(("-fps_mode", "vfr", "-enc_time_base", "filter"))
        if reversed_input.final_hold is not None:
            hold = reversed_input.final_hold / edits.speed
            last = reversed_input.video_duration / edits.speed - hold
            if fmt != "webm":
                args.extend(("-bf", "0"))
            args.extend(("-bsf:v", f"setts=duration='if(gte(PTS,round({last:.9g}/TB)-1),{hold:.9g}/TB,DURATION)'"))
    return args, duration


def _effect_args(source: Path, options: MediaOptions) -> list[str]:
    fmt, settings = options.output_format, options.encoding
    args = _source_args(source)
    if options.operation == "watermark":
        args.extend(("-f", "image2", "-pattern_type", "none", "-protocol_whitelist", "file", "-i", "watermark.png"))
        args.extend(("-filter_complex", watermark_graph(fmt, settings, options.watermark), "-map", "[video]"))
        if fmt != "gif":
            args.extend(("-map", f"{options.tracks.audio_map()}?"))
        return args + encoder_flags(fmt, settings)
    caption = options.subtitle
    if caption.burn:
        chosen_style = caption.style
        style = f":force_style='{chosen_style}'" if chosen_style else ""
        return args + _encode_args(fmt, settings=settings, final_filter=f"subtitles=filename={caption.staged_name}{style}", tracks=options.tracks)
    extension = Path(caption.staged_name).suffix
    args.extend(("-protocol_whitelist", "file", "-f", SUBTITLE_FORMATS[extension], "-i", caption.staged_name))
    encoder = "ass" if fmt == "mkv" and extension in (".ass", ".ssa") else SUBTITLE_ENCODERS[fmt]
    return args + _encode_args(fmt, settings=settings, tracks=options.tracks) + ["-map", "1:s:0", "-c:s", encoder]


def _copy_format_args(fmt: str) -> list[str]:
    if fmt in ("m2ts", "mts"):
        return ["-f", "mpegts", "-mpegts_m2ts_mode", "1"]
    return []


def _join_rate(options: MediaOptions) -> float:
    return options.encoding.frame_rate or (12 if options.output_format == "gif" else 30)


def _combined_args(
    paths: list[Path], infos: list[MediaInfo], options: MediaOptions,
    *, pictures: dict[int, tuple[str, int]], duration: float,
) -> list[str]:
    args = []
    loop_index = {"video": 0, "audio": 1}.get(options.mux_loop)
    for index, path in enumerate(paths):
        if index in pictures:
            rate = Fraction(str(_join_rate(options))).limit_denominator(1_000_000)
            args.extend(("-protocol_whitelist", "file", "-f", "image2", "-pattern_type", "none", "-framerate", str(rate),
                         "-i", pictures[index][0]))
        else:
            if index == loop_index:
                args.extend(("-stream_loop", "-1"))
            args.extend(_source_args(path))
    if options.operation == "mux":
        if not infos[0].video_size or not infos[1].has_audio:
            raise MediaError(tr("İlk dosyada video, ikinci dosyada ses bulunmalı."))
        fmt = options.output_format
        args.extend(("-map", "0:V:0"))
        limit = ["-t", f"{duration:.6f}"] if options.mux_loop else []
        if not options.tracks.mux_keep_source_audio or not infos[0].has_audio:
            return [*args, "-map", "1:a:0", "-c", "copy", *(limit or ["-shortest"]), *_copy_format_args(fmt)]
        audio = [track for track in infos[0].tracks if track.kind == "audio"]
        for output_index, track in enumerate(audio):
            args.extend(("-map", f"0:{track.index}", *track.metadata_args(output_index, fmt)))
        added = next(track for track in infos[1].tracks if track.kind == "audio")
        args.extend(("-map", f"1:{added.index}", *added.metadata_args(len(audio), fmt), "-c", "copy"))
        if duration:
            args.extend(("-t", f"{duration:.6f}"))
        return [*args, *_copy_format_args(fmt)]

    fmt, settings = options.output_format, options.encoding
    flags = encoder_flags(fmt, replace(settings, volume=1.0))
    volume = f",volume={settings.volume:g}" if settings.volume != 1.0 else ""
    count = len(paths)
    if options.operation == "mix":
        if not all(info.has_audio for info in infos):
            raise MediaError(tr("Karıştırılacak her dosyada ses bulunmalı."))
        streams = "".join(f"[{i}:a:0]" for i in range(count))
        graph = f"{streams}amix=inputs={count}:duration=longest:normalize=1{volume}[a]"
        return [*args, "-filter_complex", graph, "-map", "[a]", *flags]

    sample_rate = settings.sample_rate or 48_000
    layout = AUDIO_CHANNEL_LAYOUTS[settings.channels or 2]
    normalization = f"aresample={sample_rate},aformat=channel_layouts={layout}"
    if fmt in AUDIO_FORMATS:
        if not all(info.has_audio for info in infos):
            raise MediaError(tr("Birleştirilecek her dosyada ses bulunmalı."))
        chains = []
        for index in range(count):
            gap = options.join_gaps[index] if index < len(options.join_gaps) else 0
            pad = f",apad=pad_len={round(gap * sample_rate)}" if gap else ""
            chains.append(f"[{index}:a:0]{normalization}{pad},asetpts=PTS-STARTPTS[a{index}]")
        streams = "".join(f"[a{i}]" for i in range(count))
        chains.append(f"{streams}concat=n={count}:v=0:a=1{volume}[a]")
        return [*args, "-filter_complex", ";".join(chains), "-map", "[a]", *flags]

    if not all(info.video_size and info.duration for info in infos):
        raise MediaError(tr("Birleştirilecek her videonun görüntüsü ve süresi okunabilmeli."))
    width, height = infos[0].video_size
    width += width % 2
    height += height % 2
    fps = _join_rate(options)
    pixel_format = "yuv420p10le" if settings.codec == "vvc" else "yuv420p"
    use_audio = fmt != "gif" and not settings.mute
    chains = []
    for i, info in enumerate(infos):
        picture_frames = pictures[i][1] if i in pictures else 0
        still = f",tpad=stop_mode=clone:stop={picture_frames - 1}" if i in pictures and picture_frames > 1 else ""
        chains.append(
            f"[{i}:V:0]scale={width}:{height}:force_original_aspect_ratio=decrease:force_divisible_by=2,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1{still},fps={fps:g},format={pixel_format},setpts=PTS-STARTPTS[v{i}]"
        )
        if use_audio:
            audio = f"[{i}:a:0]{normalization},apad" if info.has_audio else f"anullsrc=r={sample_rate}:cl={layout}"
            chains.append(f"{audio},atrim=duration={info.duration:.6f},asetpts=PTS-STARTPTS[a{i}]")
    streams = "".join(f"[v{i}][a{i}]" if use_audio else f"[v{i}]" for i in range(count))
    audio_output = "[a_input]" if use_audio else ""
    chains.append(f"{streams}concat=n={count}:v=1:a={int(use_audio)}[v_input]{audio_output}")
    chains.append(f"[v_input]{','.join(video_filters(fmt, settings))}[v]")
    if fmt == "gif":
        chains.append(gif_palette("[v]", "[gif]"))
        return [*args, "-filter_complex", ";".join(chains), "-map", "[gif]", *flags]
    if use_audio:
        if volume:
            chains.append(f"[a_input]{volume[1:]}[a]")
            audio_output = "[a]"
        return [*args, "-filter_complex", ";".join(chains), "-map", "[v]", "-map", audio_output, *flags]
    return [*args, "-filter_complex", ";".join(chains), "-map", "[v]", *flags]


def _prepare_join_pictures(
    paths: list[Path], infos: list[MediaInfo], options: MediaOptions, rows: set[int], stage: Path,
    progress: Callable[[float], None], cancelled: Callable[[], bool],
) -> dict[int, tuple[str, int]]:
    ordered = sorted(rows)
    first_size = infos[0].video_size
    canvas = tuple(side + side % 2 for side in first_size) if first_size else None
    settings = options.encoding
    profile = DEVICE_PROFILES.get(settings.profile)
    bounds = profile[1] if profile else settings.size or (8192, 8192)
    try:
        size = stage_pictures([paths[row] for row in ordered], stage, bounds, progress, cancelled, canvas_size=canvas)
    except ValueError as error:
        raise MediaError(str(error)) from error
    if cancelled() or size is None:
        raise MediaCancelled(tr("İşlem durduruldu."))
    fps = _join_rate(options)
    frames = max(1, round(options.picture_video.seconds * fps))
    for row in rows:
        infos[row] = MediaInfo(frames / fps, size, False)
    return {row: (f"slide-{index:08d}.png", frames) for index, row in enumerate(ordered)}


def _run(
    ffmpeg: Path, args: list[str], destination: Path, duration: float,
    progress: Callable[[float], None], cancelled: Callable[[], bool],
    *, discard_output: bool = False, workdir: Path | None = None, motion_analysis: bool = False,
    render_to: str | None = None, strip_metadata: bool = True, allow_empty: bool = False,
) -> None:
    if cancelled():
        raise MediaCancelled(tr("İşlem durduruldu."))
    with tempfile.TemporaryFile(dir=destination.parent) as errors:
        command = [
            str(ffmpeg), "-hide_banner", "-loglevel", "error", "-nostdin", "-n",
            "-progress", "pipe:1", "-nostats", *args,
            *(["-map_metadata", "-1", "-map_chapters", "-1"] if strip_metadata else []),
            os.devnull if discard_output else render_to or str(destination),
        ]
        try:
            process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                       stderr=errors, creationflags=_HIDDEN, cwd=workdir or destination.parent,
                                       env={**os.environ, "OMP_NUM_THREADS": "2"} if motion_analysis else None)
        except OSError as error:
            raise MediaError(tr("FFmpeg başlatılamadı. {error}", error=error)) from error
        lines: queue.Queue[bytes | None] = queue.Queue()

        def read_progress() -> None:
            try:
                for line in process.stdout:
                    if line.startswith(b"out_time_us="):
                        lines.put(line)
            finally:
                lines.put(None)

        reader = Thread(target=read_progress, daemon=True)
        reader.start()
        try:
            while True:
                if cancelled():
                    raise MediaCancelled(tr("İşlem durduruldu."))
                try:
                    line = lines.get(timeout=0.15)
                except queue.Empty:
                    continue
                if line is None:
                    break
                timestamp = line.partition(b"=")[2].strip()
                if duration and timestamp.lstrip(b"-").isdigit():
                    progress(max(0.0, min(0.99, int(timestamp) / 1_000_000 / duration)))
            if process.wait() != 0:
                errors.seek(0)
                raise MediaError(_tool_error(errors.read(8192)))
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
            reader.join()
            process.stdout.close()
    if not discard_output and (not destination.is_file() or (not allow_empty and not destination.stat().st_size)):
        raise MediaError(tr("FFmpeg kullanılabilir bir çıktı oluşturmadı."))


def _encode_to_limit(
    ffmpeg: Path, args: list[str], output: Path, duration: float, encoding: EncodingOptions, audio_tracks: int, maximum: int,
    progress: Callable[[float], None], cancelled: Callable[[], bool], *, motion_analysis: bool = False, mixed_audio: bool = False,
) -> None:
    if not duration:
        raise MediaError(tr("Dosya boyutu sınırını uygulamak için videonun süresi okunabilmeli."))
    reserve = max(2048, int(maximum * 0.035))
    audio_bps = (encoding.audio_kbps or 192) * 1000 * audio_tracks
    budget_bps = int((maximum - reserve) * 8 / duration) - audio_bps
    log = str(output.parent / "video-pass")

    # At most two attempts. A complete result is published only when it meets the byte limit.
    for attempt in range(2):
        if budget_bps < 10_000:
            raise MediaError(tr("Bu dosya boyutu video ve ses için çok düşük. Sınırı yükseltin veya ses bit hızını azaltın."))
        tuned = replace_flags([argument for argument in args if argument != "-an"], ("-crf", "-b:v"), ("-b:v", str(budget_bps)))
        first = replace_flags(tuned, ("-c:a", "-b:a", "-ac", "-ar", "-af", "-movflags"))
        if mixed_audio:
            first = replace_flags(first, ("-filter_complex",))
            first = [argument for flag, value in zip(first[::2], first[1::2])
                     if flag != "-map" or not value.startswith("[mixed_audio") for argument in (flag, value)]
        first.extend(("-an", "-sn", "-pass", "1", "-passlogfile", log, "-f", "null"))
        _run(ffmpeg, first, output, duration, lambda x: progress(attempt * 0.5 + x * 0.25), cancelled,
             discard_output=True, motion_analysis=motion_analysis)
        second = [*tuned, "-pass", "2", "-passlogfile", log]
        if not audio_tracks:
            second.append("-an")
        _run(ffmpeg, second, output, duration, lambda x: progress(attempt * 0.5 + 0.25 + x * 0.25), cancelled,
             motion_analysis=motion_analysis)
        actual = output.stat().st_size
        if actual <= maximum:
            return
        output.unlink()
        budget_bps = int(budget_bps * (maximum / actual) * 0.9)
    raise MediaError(tr("Seçilen dosya boyutu sınırına ulaşılamadı. Biraz daha yüksek bir sınır seçin."))


def _split_by_size(
    source: Path, info: MediaInfo, options: MediaOptions, track_args: list[str], stage: Path, ffmpeg: Path, ffprobe: Path,
    progress: Callable[[float], None], cancelled: Callable[[], bool],
) -> list[tuple[Path, str]]:
    fmt = options.output_format
    maximum = int(options.segment_mib * 1024 * 1024)
    # Use source sample or frame boundaries when their time base is known.
    video = fmt in VIDEO_FORMATS
    clock = info.constant_frame_rate if video else info.sample_rate
    ticks_per_second = float(clock or 1_000_000)
    total = max(1, round(info.duration * ticks_per_second))
    minimum = 1 if video and clock else math.ceil((0.1 if video else 0.01) * ticks_per_second)
    start = 0
    target = round(maximum * 0.94 * total / max(1, source.stat().st_size))
    encoding = _encode_args(fmt, settings=options.encoding, tracks=options.tracks)
    parts = []
    reported = 0.0

    while start < total:
        if len(parts) >= 1000:
            raise MediaError(tr("Bu boyut sınırı 1000’den fazla parça üretir. Sınırı yükseltin."))
        remaining = total - start
        length = min(remaining, max(minimum, target))
        if remaining - length < minimum:
            length = remaining
        output = stage / f"{len(parts)}.{fmt}"

        def report(part: float) -> None:
            nonlocal reported
            reported = max(reported, 0.99 * (start + 0.4 * length * part) / total)
            progress(reported)

        while True:
            seconds = length / ticks_per_second
            args = [*_source_args(source, start / ticks_per_second), "-t", f"{seconds:.6f}", *encoding, *track_args]
            _run(ffmpeg, args, output, seconds, report, cancelled)
            actual = output.stat().st_size
            if actual <= maximum:
                break
            output.unlink()
            shorter = max(minimum, math.floor(min(length * 0.85, length * maximum / actual * 0.92, remaining - minimum)))
            if shorter >= length:
                raise MediaError(tr("Bir parça seçilen boyuta sığmıyor. Boyut sınırını yükseltin veya bit hızını azaltın."))
            length = shorter

        result = probe(output, ffprobe)
        if not (result.video_size if video else result.has_audio):
            raise MediaError(tr("Bu boyutta oynatılabilir bir parça üretilemedi. Daha yüksek bir sınır seçin."))
        parts.append((output, f"-{len(parts) + 1:03}"))
        start += length
        target = round(length * maximum / actual * 0.94)
        reported = max(reported, 0.99 * start / total)
        progress(reported)
    return parts


def _output_stem(source: Path, suffix: str, label: str | None) -> str:
    tag = suffix + (f"-{label}" if label is not None else "")
    if not tag:
        return source.stem
    # Leave room for both the format suffix and the collision counter.
    codec, limit = ("utf-16-le", 482) if os.name == "nt" else ("utf-8", 241)
    available = limit - len(tag.encode(codec))
    return source.stem.encode(codec, errors="surrogatepass")[:available].decode(codec, errors="ignore").rstrip(". ") + tag


def _extract_tracks(source: Path, options: MediaOptions, destination: Path, ffmpeg: Path, ffprobe: Path, progress, cancelled) -> list[Path]:
    info = probe(source, ffprobe)
    selection = options.tracks
    wanted = set(selection.extract_indices)
    if wanted:
        selected = [track for track in info.tracks if track.index in wanted]
        if len(selected) != len(wanted):
            raise MediaError(tr("İstenen medya kanallarından biri kaynakta bulunamadı."))
    else:
        selected = [track for track in info.tracks if track.kind in selection.extract_kinds]
    if not selected:
        raise MediaError(tr("Kaynakta seçilen türde medya kanalı bulunamadı."))
    start, end = options.start, options.end
    limited = start > 0 or end is not None
    if limited and info.duration:
        if start >= info.duration:
            raise MediaError(tr("Başlangıç zamanı dosyanın süresini aşıyor."))
        end = min(end, info.duration) if end is not None else info.duration
    length = end - start if end is not None else 0
    destination.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination, prefix=".formatlas-kanallar-") as temporary:
        folder = Path(temporary) / "kanallar"
        folder.mkdir()
        for index, track in enumerate(selected):
            suffix, flags = track.extraction_spec()
            output = folder / f"{track.file_stem}.{suffix}"
            text_subtitle = limited and suffix in ("srt", "ass", "vtt")
            clip_packets = limited and not text_subtitle
            search = start if clip_packets and track.kind == "video" else 0
            args = [*_source_args(source, search), "-map", f"0:{track.index}", *flags, *track.metadata_args(0, suffix)]
            if clip_packets and start and track.kind != "video":
                args.extend(("-ss", f"{start:.6f}"))
            if clip_packets and length:
                args.extend(("-t", f"{length:.6f}"))
            try:
                _run(ffmpeg, args, output, length if clip_packets else info.duration,
                     lambda part: progress(0.99 * (index + part) / len(selected)), cancelled,
                     allow_empty=limited and track.kind == "subtitle")
                empty = not output.stat().st_size
                if empty or (text_subtitle and not clip_text_subtitles(output, start, end)):
                    output.unlink()
            except MediaCancelled:
                raise
            except (MediaError, OSError, ValueError) as error:
                raise MediaError(tr("{track} ayrı kaydedilemedi.\n{error}", track=track.description, error=error)) from error
            progress((index + 1) / len(selected) * 0.99)
        if cancelled():
            raise MediaCancelled(tr("İşlem durduruldu."))
        if not any(folder.iterdir()):
            raise MediaError(tr("Seçilen zaman aralığında kaydedilecek kanal verisi bulunamadı."))
        published = _publish_directory(folder, destination, _output_stem(source, "-kanallar", options.output_label))
    progress(1)
    return [published]


def _write_cover_image(source: Path, cover: EmbeddedCover, output: Path, ffmpeg: Path, cancelled) -> None:
    if cover.attachment:
        args = [f"-dump_attachment:{cover.index}", str(output), *_source_args(source), "-t", "0", "-f", "null"]
        _run(ffmpeg, args, output, 0, lambda _: None, cancelled, discard_output=True)
        if not output.is_file() or not output.stat().st_size:
            raise MediaError(tr("Gömülü kapak okunamadı."))
    else:
        codec = "png" if cover.needs_encoding else "copy"
        args = [*_source_args(source), "-map", f"0:{cover.index}", "-frames:v", "1", "-c:v", codec,
                "-f", "image2", "-update", "1"]
        _run(ffmpeg, args, output, 0, lambda _: None, cancelled)


def _export_covers(source: Path, options: MediaOptions, destination: Path, ffmpeg: Path, ffprobe: Path, progress, cancelled) -> list[Path]:
    covers = embedded_covers(_inspect_media(source, ffprobe).get("streams", []))
    if not covers:
        raise MediaError(tr("Dosyada çıkarılabilecek bir kapak görseli bulunamadı."))
    destination.mkdir(parents=True, exist_ok=True)
    stem = _output_stem(source, "-kapak", options.output_label)
    with tempfile.TemporaryDirectory(dir=destination, prefix=".formatlas-kapak-") as temporary:
        stage = Path(temporary) / "kapaklar"
        stage.mkdir()
        for index, cover in enumerate(covers, start=1):
            output = stage / f"kapak-{index:02d}.{cover.suffix}"
            _write_cover_image(source, cover, output, ffmpeg, cancelled)
            progress(0.99 * index / len(covers))
        if cancelled():
            raise MediaCancelled(tr("İşlem durduruldu."))
        published = _publish(output, destination, stem, output.suffix) if len(covers) == 1 else _publish_directory(stage, destination, stem)
    progress(1)
    return [published]


def _edit_media_tags(source: Path, options: MediaOptions, destination: Path, ffmpeg: Path, ffprobe: Path, progress, cancelled) -> list[Path]:
    fmt = source.suffix.lower().lstrip(".")
    settings = options.tags
    details = _inspect_media(source, ffprobe)
    streams = details.get("streams", [])
    covers = embedded_covers(streams)
    if fmt == "mov" and (settings.cover or (covers and not settings.remove_cover)):
        raise MediaError(tr("MOV dosyasına kapak eklemek veya kapağı korumak için önce MP4 ya da MKV biçimine dönüştürün."))
    destination.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination, prefix=".formatlas-etiket-") as temporary:
        stage = Path(temporary)
        inputs = _source_args(source)
        cover_flags = []
        matroska = fmt in MATROSKA_FORMATS
        replace_covers = settings.cover is not None or settings.remove_cover
        skip = {cover.index for cover in covers} if matroska or replace_covers else set()
        source_streams = [stream for stream in streams if stream["index"] not in skip]
        pictures = []
        if settings.cover:
            try:
                new_cover = convert_image(settings.cover, ConversionOptions("PNG", stage)).destination
            except (ConversionError, OSError, ValueError) as error:
                raise MediaError(tr("Kapak görseli okunamadı. {error}", error=error)) from error
            if matroska:
                pictures = [(new_cover, "image/png")]
            else:
                inputs.extend(("-protocol_whitelist", "file", "-format_whitelist", "image2", "-f", "image2",
                               "-pattern_type", "none", "-i", str(new_cover)))
                video_index = sum(stream.get("codec_type") == "video" for stream in source_streams)
                cover_flags.extend(("-map", "1:v:0", f"-disposition:v:{video_index}", "attached_pic"))
                if fmt in ("mp3", "flac"):
                    cover_flags.extend((f"-metadata:s:v:{video_index}", "comment=Cover (front)"))
        elif matroska and not replace_covers:
            for cover in covers:
                image = stage / f"original-{cover.index}.{cover.suffix}"
                _write_cover_image(source, cover, image, ffmpeg, cancelled)
                pictures.append((image, cover.mime))
        if matroska:
            attached = sum(stream.get("codec_type") == "attachment" for stream in source_streams)
            for ordinal, (picture, mime) in enumerate(pictures, start=1):
                index = attached + ordinal - 1
                stem = "cover" if ordinal == 1 else f"cover{ordinal}"
                name = stem + picture.suffix.lower()
                cover_flags.extend(("-attach", str(picture), f"-metadata:s:t:{index}", f"mimetype={mime}",
                                    f"-metadata:s:t:{index}", f"filename={name}"))
        args = [*inputs, "-map", "0", *(arg for index in sorted(skip) for arg in ("-map", f"-0:{index}")),
                "-c", "copy", "-map_metadata:g", "-1" if settings.clear_tags else "0", "-map_chapters", "0", *cover_flags]
        if fmt == "mov":
            args.extend(("-movflags", "use_metadata_tags"))
        for key, value in settings.fields:
            args.extend(("-metadata", f"{key}={value}"))
        try:
            duration = float(details.get("format", {}).get("duration", 0))
        except (TypeError, ValueError):
            duration = 0
        output = stage / f"edited.{fmt}"
        _run(ffmpeg, args, output, duration, lambda value: progress(value * 0.99), cancelled, strip_metadata=False)
        result = _inspect_media(output, ffprobe)
        expected_covers = 1 if settings.cover else 0 if settings.remove_cover else len(covers)
        if len(embedded_covers(result.get("streams", []))) != expected_covers:
            raise MediaError(tr("Kapak bilgisi çıktı biçimine yazılamadı."))
        written = {key.lower(): value for key, value in result.get("format", {}).get("tags", {}).items()}
        rejected = [tr(EDITABLE_TAGS[key]) for key, value in settings.fields if bool(value) != bool(written.get(key))]
        if rejected:
            raise MediaError(tr("Bu etiketler çıktı biçimine yazılamadı. {tags}", tags=", ".join(rejected)))
        if cancelled():
            raise MediaCancelled(tr("İşlem durduruldu."))
        published = _publish(output, destination, _output_stem(source, "-etiketli", options.output_label), source.suffix)
    progress(1)
    return [published]


def _retained_subtitles(info: MediaInfo, fmt: str, *, copy_only: bool = False) -> list[str]:
    codec = SUBTITLE_OUTPUTS[fmt]
    args = []
    subtitles = [track for track in info.tracks if track.kind == "subtitle"]
    for track in subtitles:
        if copy_only and (track.codec == "mov_text" if fmt == "mkv" else track.codec != codec):
            raise MediaError(tr("{track} bu çıktı biçimine yeniden kodlanmadan aktarılamıyor. Uyumlu bir biçim seçin.", track=track.description))
        if codec != "copy" and track.codec not in TEXT_SUBTITLE_CODECS:
            raise MediaError(tr("{track} görsel tabanlı bir altyazı. Bu kanalı korumak için MKV seçin.", track=track.description))
        args.extend(("-map", f"0:{track.index}", *track.metadata_args(track.ordinal - 1, fmt)))
    if subtitles:
        args.extend(("-c:s", "copy" if copy_only else codec))
        for track in subtitles:
            if fmt == "mkv" and track.codec == "mov_text":
                args.extend((f"-c:s:{track.ordinal - 1}", "srt"))
    return args


def _separate_music(source: Path, options: MediaOptions, destination: Path, ffmpeg: Path, ffprobe: Path, progress, cancelled) -> list[Path]:
    try:
        engine = separation_engine()
    except ToolError as error:
        raise MediaError(str(error)) from error
    info = probe(source, ffprobe)
    if not info.has_audio:
        raise MediaError(tr("Vokal ayırmak için ses kanalı bulunan bir dosya seçin."))
    destination.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination, prefix=".formatlas-ayirma-") as temporary:
        stage = Path(temporary)
        audio = stage / "kaynak.wav"
        args = [*_source_args(source), "-map", "0:a:0", "-c:a", "pcm_f32le", "-ar", "44100", "-ac", "2"]
        _run(ffmpeg, args, audio, info.duration, lambda part: progress(0.12 * part), cancelled)
        progress(0.12)
        folder = stage / "parcalar"
        folder.mkdir()
        try:
            separate_sources(audio, folder, engine, options.output_format, options.four_stems,
                             lambda part: progress(0.12 + 0.86 * part), cancelled)
        except ToolCancelled as error:
            raise MediaCancelled(str(error)) from error
        except ToolError as error:
            raise MediaError(str(error)) from error
        if cancelled():
            raise MediaCancelled(tr("İşlem durduruldu."))
        published = _publish_directory(folder, destination, _output_stem(source, "-ayrilan-sesler", options.output_label))
    progress(1)
    return [published]


def _export_frames(source: Path, options: MediaOptions, destination: Path, ffmpeg: Path, ffprobe: Path, progress, cancelled) -> list[Path]:
    info = probe(source, ffprobe)
    if not info.video_size:
        raise MediaError(tr("Kaynakta video kanalı bulunamadı."))
    settings, fmt = options.frames, options.output_format
    if info.duration and settings.start >= info.duration:
        raise MediaError(tr("Kare zamanı videonun süresini aşıyor."))
    end = min(settings.end, info.duration) if settings.end is not None and info.duration else settings.end or info.duration
    duration = max(0, end - settings.start)
    if settings.mode == "all":
        args = _source_args(source, settings.start)
    else:
        # Keep the frame preceding a non-frame-aligned seek and sample the displayed frame.
        args = ["-copyts", "-start_at_zero", *_input_flags(source), "-ss", f"{settings.start:.9g}",
                "-noaccurate_seek", "-i", str(source)]
        interval = settings.interval if settings.mode == "interval" else 1
        filters = f"setpts=PTS-{settings.start:.9g}/TB,fps=fps=1/{interval:.9g}:round=up:start_time=0:eof_action=pass"
        args.extend(("-vf", filters))
    args.extend(("-map", "0:V:0", "-an", "-fps_mode", "passthrough", *FRAME_FORMATS[fmt], "-f", "image2"))
    if fmt in ("jpg", "jpeg"):
        args.extend(("-q:v", str(31 - round(29 * (settings.quality - 1) / 99))))
    destination.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination, prefix=".formatlas-kare-") as temporary:
        stage = Path(temporary)
        if settings.mode == "single":
            args.extend(("-frames:v", "1", "-update", "1"))
            expected = stage / f"frame.{fmt}"
            _run(ffmpeg, args, expected, 0, progress, cancelled, render_to=expected.name)
            if cancelled():
                raise MediaCancelled(tr("İşlem durduruldu."))
            stem = _output_stem(source, f"-kare-{round(settings.start * 1000)}ms", options.output_label)
            output = _publish(expected, destination, stem, f".{fmt}")
        else:
            if duration:
                args.extend(("-t", f"{duration:.9g}"))
            images = stage / "kareler"
            images.mkdir()
            expected = images / f"kare-00000001.{fmt}"
            args.extend(("-start_number", "1"))
            _run(ffmpeg, args, expected, duration, progress, cancelled, render_to=f"kare-%08d.{fmt}")
            if cancelled():
                raise MediaCancelled(tr("İşlem durduruldu."))
            output = _publish_directory(images, destination, _output_stem(source, "-kareler", options.output_label))
    progress(1)
    return [output]


def _pictures_to_video(paths: list[Path], options: MediaOptions, destination: Path, ffmpeg: Path, ffprobe: Path, progress, cancelled) -> list[Path]:
    fmt, encoding = options.output_format, options.encoding
    mux_picture = options.operation == "mux"
    soundtrack = options.picture_video.soundtrack
    if mux_picture:
        soundtrack = paths[1]
    elif fmt == "gif" or encoding.mute:
        soundtrack = None
    pictures = paths[:1] if mux_picture else paths
    slide_seconds = options.picture_video.seconds
    if soundtrack is not None:
        soundtrack = soundtrack.expanduser().resolve()
        if not soundtrack.is_file() or soundtrack.suffix.lower().lstrip(".") not in MEDIA_INPUTS:
            raise MediaError(tr("Arka plan sesi için ses kanalı bulunan bir dosya seçin."))
        source_audio = probe(soundtrack, ffprobe)
        if not source_audio.has_audio:
            raise MediaError(tr("Arka plan sesi için ses kanalı bulunan bir dosya seçin."))
        if mux_picture:
            if not source_audio.duration:
                raise MediaError(tr("Videonun süresini belirlemek için ses dosyasının süresi okunabilmeli."))
            slide_seconds = source_audio.duration
    profile = DEVICE_PROFILES.get(encoding.profile)
    bounds = profile[1] if profile else encoding.size or (8192, 8192)
    rate = 30 if profile else encoding.frame_rate or {"gif": 12, "mpg": 25}.get(fmt, 30)
    frame_rate = Fraction(str(rate)).limit_denominator(1_000_000)
    frames_per_picture = max(1, round(slide_seconds * rate))
    frames = len(pictures) * frames_per_picture
    duration = float(frames / frame_rate)
    destination.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination, prefix=".formatlas-dizi-") as temporary:
        stage = Path(temporary)
        try:
            stage_pictures(
                pictures, stage, bounds, lambda part: progress(part * 0.3), cancelled,
                canvas_size=encoding.size if encoding.frame_mode != "fit" else None, frame_mode=encoding.frame_mode,
            )
        except ValueError as error:
            raise MediaError(str(error)) from error
        args = ["-protocol_whitelist", "file", "-format_whitelist", "image2", "-f", "image2", "-pattern_type", "sequence",
                "-start_number", "0", "-framerate", str(frame_rate / frames_per_picture), "-i", "slide-%08d.png"]
        if soundtrack is not None:
            args.extend(_source_args(soundtrack))
        args.extend(_encode_args(fmt, settings=replace(encoding, size=None, frame_rate=rate),
                                 audio_filters=("apad",) if soundtrack else (), audio_index=int(soundtrack is not None)))
        args.extend(("-t", f"{duration:.9g}", "-frames:v", str(frames)))
        stem = _output_stem(paths[0], "-sesli" if mux_picture else "-dizi", options.output_label)
        if fmt == HLS_FORMAT:
            package = stage / "playlist"
            package.mkdir()
            expected = package / "index.m3u8"
            args.extend(hls_output_args(package, stage, options.hls_segment))
        else:
            expected = stage / f"video.{fmt}"
        _run(ffmpeg, args, expected, duration, lambda part: progress(0.3 + part * 0.7), cancelled, workdir=stage)
        if not probe(expected, ffprobe).video_size:
            raise MediaError(tr("Oluşturulan dosyada okunabilir video bulunamadı."))
        if cancelled():
            raise MediaCancelled(tr("İşlem durduruldu."))
        if fmt == HLS_FORMAT:
            output = _publish_directory(expected.parent, destination, f"{stem}-HLS") / expected.name
        else:
            output = _publish(expected, destination, stem, f".{fmt}")
    progress(1)
    return [output]


def _convert_midi_sources(
    paths: list[Path], options: MediaOptions, progress: Callable[[float], None], cancelled: Callable[[], bool],
) -> list[Path]:
    if options.output_format not in AUDIO_FORMATS or options.join_copy:
        raise MediaError(tr("MIDI kuyruğu için WAV, MP3, FLAC veya başka bir kodlanan ses çıktısı seçin."))
    destination = options.output_dir.expanduser().resolve()
    destination.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".formatlas-midi-", dir=destination) as temporary:
        prepared = paths.copy()
        midi_rows = [row for row, path in enumerate(paths) if path.suffix.lower()[1:] in MIDI_INPUTS]
        for stage, row in enumerate(midi_rows, start=1):
            if cancelled():
                raise MediaCancelled(tr("İşlem durduruldu."))
            source = paths[row]
            folder = Path(temporary) / f"{row:06d}"
            folder.mkdir()
            output = folder / f"{source.stem}.wav"
            try:
                render_midi(source, output, options.midi_soundfont, cancelled=cancelled)
            except ToolCancelled as error:
                raise MediaCancelled(str(error)) from error
            except (ToolError, OSError) as error:
                raise MediaError(tr("{name} çalınabilir sese dönüştürülemedi. {error}", name=source.name, error=error)) from error
            prepared[row] = output
            progress(.25 * stage / len(midi_rows))
        return process_media(prepared, options, progress=lambda fraction: progress(.25 + .75 * fraction), cancelled=cancelled)


def process_media(
    paths: list[Path], options: MediaOptions, *,
    progress: Callable[[float], None] = lambda _: None,
    cancelled: Callable[[], bool] = lambda: False,
) -> list[Path]:
    """Process a single input, or an ordered group for join, mix and mux."""
    paths = [path.expanduser().resolve() for path in paths]
    operation = options.operation
    grouped = operation in ("join", "mix", "mux", "slideshow")
    if operation == "mux" and len(paths) != 2:
        raise MediaError(tr("Sırayla bir video veya fotoğraf ve bir ses dosyası ekleyin."))
    if operation in ("join", "mix") and len(paths) < 2 and not options.intro:
        raise MediaError(tr("En az iki medya dosyası ekleyin."))
    if not paths or (not grouped and len(paths) != 1):
        raise MediaError(tr("Bu işlem her seferinde bir dosya alır."))
    if options.join_gaps and len(options.join_gaps) != len(paths) - 1:
        raise MediaError(tr("Ardışık her dosya çifti için bir sessizlik süresi girin. Aralık olmayacaksa 0 girin."))
    supported = media_inputs(operation)
    if any(not path.is_file() or path.suffix.lower().lstrip(".") not in supported for path in paths):
        raise MediaError(tr("Kaynak dosya bulunamadı veya medya biçimi desteklenmiyor."))
    if any(path.suffix.lower()[1:] in MIDI_INPUTS for path in paths):
        return _convert_midi_sources(paths, options, progress, cancelled)

    ffmpeg = media_tool("ffmpeg")
    ffprobe = media_tool("ffprobe")
    fmt = options.output_format
    size_split = options.segment_mib is not None
    maximum = None
    if options.encoding.limit_mib is not None:
        maximum = int(options.encoding.limit_mib * 1024 * 1024)
    elif options.encoding.limit_percent is not None:
        maximum = paths[0].stat().st_size * options.encoding.limit_percent // 100
    picture_rows = {index for index, path in enumerate(paths) if operation == "join" and is_join_picture(path)}
    if picture_rows and fmt in AUDIO_FORMATS:
        raise MediaError(tr("Görselleri birleştirmek için MP4, MKV veya başka bir video biçimi seçin."))
    if picture_rows and options.join_copy:
        raise MediaError(tr("Görselleri birleştirmek için yeniden kodlamadan birleştirme seçeneğini kapatın."))
    edits = options.edits
    editing = edits != EditOptions()
    motion = bool(edits.stabilization and fmt in VIDEO_FORMATS)
    clip = None
    destination = options.output_dir.expanduser().resolve()
    if cancelled():
        raise MediaCancelled(tr("İşlem durduruldu."))
    if operation == "frames":
        return _export_frames(paths[0], options, destination, ffmpeg, ffprobe, progress, cancelled)
    if operation == "streams":
        return _extract_tracks(paths[0], options, destination, ffmpeg, ffprobe, progress, cancelled)
    if operation == "cover":
        return _export_covers(paths[0], options, destination, ffmpeg, ffprobe, progress, cancelled)
    if operation == "tags":
        return _edit_media_tags(paths[0], options, destination, ffmpeg, ffprobe, progress, cancelled)
    if operation == "separate":
        return _separate_music(paths[0], options, destination, ffmpeg, ffprobe, progress, cancelled)
    if options.music:
        if options.music.random_folder:
            soundtrack, = background_music_choices(options.music.source, 1, cancelled=cancelled, ffprobe=ffprobe)
            options = replace(options, music=replace(options.music, source=soundtrack, random_folder=False))
        soundtrack = options.music.source.expanduser().resolve()
        if soundtrack.suffix.lower().lstrip(".") not in MEDIA_INPUTS or not probe(soundtrack, ffprobe).has_audio:
            raise MediaError(tr("Arka plan için ses kanalı bulunan bir dosya seçin."))
    if operation == "slideshow" or (operation == "mux" and is_join_picture(paths[0])):
        if options.mux_loop:
            raise MediaError(tr("Yineleme için görüntü kaynağı olarak video seçin."))
        return _pictures_to_video(paths, options, destination, ffmpeg, ffprobe, progress, cancelled)
    if operation == "recover":
        # Attempt demuxing even when a damaged file fails the initial probe.
        try:
            duration = probe(paths[0], ffprobe).duration
        except MediaError:
            duration = 0
        mapping = ["-map", "0:a:0"] if fmt in COPY_AUDIO_FORMATS else ["-map", "0:V:0?", "-map", "0:a:0?"]
        copy_options = ["-c", "copy", *_copy_format_args(fmt)]
        plans = [(_source_args(paths[0], recover=True) + mapping + copy_options, duration, "-kurtarilan")]
    else:
        infos = []
        inspections = []
        for index, path in enumerate(paths):
            if cancelled():
                raise MediaCancelled(tr("İşlem durduruldu."))
            if options.join_copy:
                details = _inspect_media(path, ffprobe, hash_data=True)
                inspections.append(details)
                infos.append(_media_info(details))
            else:
                infos.append(MediaInfo(0, None, False) if index in picture_rows else probe(path, ffprobe))
        if not grouped:
            info = infos[0]
            number = options.tracks.audio_number
            if number is not None and not any(track.kind == "audio" and track.ordinal == number for track in info.tracks):
                raise MediaError(tr("Kaynakta {number}. ses parçası bulunamadı.", number=number))
            if fmt in AUDIO_FORMATS and not info.has_audio:
                raise MediaError(tr("Kaynakta ses kanalı bulunamadı."))
            if fmt in VIDEO_FORMATS and not info.video_size:
                raise MediaError(tr("Kaynakta video kanalı bulunamadı. Bir ses biçimi seçin."))
            if operation == "split":
                if not info.duration:
                    raise MediaError(tr("Parçalara bölmek için dosyanın süresi okunabilmeli."))
                count = 0 if size_split else math.ceil(info.duration / options.segment - 1e-8)
                if count > 1000:
                    raise MediaError(tr("Bu süre 1000’den fazla parça üretir. Daha uzun bir parça süresi girin."))
                plans = []
                for index in range(count):
                    start = index * options.segment
                    length = min(options.segment, info.duration - start)
                    args = _source_args(paths[0], start) + ["-t", f"{length:.6f}"] + _encode_args(fmt, settings=options.encoding, tracks=options.tracks)
                    plans.append((args, length, f"-{index + 1:03}"))
            elif operation in ("trim", "fasttrim"):
                if info.duration and options.start >= info.duration:
                    raise MediaError(tr("Başlangıç zamanı dosyanın süresini aşıyor."))
                end = min(options.end, info.duration) if info.duration else options.end
                length = end - options.start
                if operation == "fasttrim":
                    mapping = [] if fmt in COPY_AUDIO_FORMATS else ["-map", "0:V:0"]
                    if info.has_audio:
                        mapping.extend(("-map", options.tracks.audio_map()))
                    args = [*_source_args(paths[0], options.start), "-t", f"{length:.6f}", *mapping,
                            "-c", "copy", "-avoid_negative_ts", "make_zero", *_copy_format_args(fmt)]
                    duration = length
                elif editing or options.music:
                    clip = length
                    args, duration = ([], length) if edits.reverse else _edited_args(paths[0], info, options, clip)
                else:
                    args = _source_args(paths[0], options.start) + ["-t", f"{length:.6f}"] + _encode_args(fmt, settings=options.encoding, tracks=options.tracks)
                    duration = length
                plans = [(args, duration, "-kesit")]
            elif operation == "crop" or operation in AREA_EFFECTS:
                width, height = info.video_size
                regions = (options.region, *options.additional_regions)
                for index, (x, y, w, h) in enumerate(regions, start=1):
                    if x + w > width or y + h > height:
                        raise MediaError(tr("{index}. bölge {width} × {height} px görüntünün dışına çıkıyor.", index=index, width=width, height=height))
                    if operation == "delogo" and (x < 2 or y < 2 or x + w > width - 2 or y + h > height - 2):
                        raise MediaError(tr("{index}. logo bölgesi ile görüntünün kenarları arasında en az 2 px boşluk bırakın.", index=index))
                if operation in AREA_EFFECTS and info.duration and options.start >= info.duration:
                    raise MediaError(tr("Başlangıç zamanı dosyanın süresini aşıyor."))
                vf = area_filter(operation, regions, options.start, options.end, options.blur_strength)
                args = _source_args(paths[0]) + _encode_args(fmt, vf, options.encoding, tracks=options.tracks)
                suffix = {"crop": "-kirpildi", "delogo": "-logosuz", "blur": "-bulanik"}[operation]
                plans = [(args, info.duration, suffix)]
            elif operation in ("watermark", "subtitles"):
                suffix = "-filigranli" if operation == "watermark" else "-altyazili"
                plans = [(_effect_args(paths[0], options), info.duration, suffix)]
            elif editing or options.music:
                args, duration = ([], info.duration) if edits.reverse else _edited_args(paths[0], info, options, clip=None)
                plans = [(args, duration, "")]
            else:
                plans = [(_source_args(paths[0]) + _encode_args(fmt, settings=options.encoding, tracks=options.tracks), info.duration, "")]
            track_args = _retained_subtitles(info, fmt, copy_only=operation == "fasttrim") if options.tracks.keep_subtitles else []
            if options.tracks.all_audio or number is not None or operation == "fasttrim":
                selected_audio = None if options.tracks.all_audio else number or 1
                audio_tracks = [track for track in info.tracks if track.kind == "audio" and (
                    selected_audio is None or track.ordinal == selected_audio
                )]
                for index, track in enumerate(audio_tracks):
                    track_args.extend(track.metadata_args(index, fmt))
            if track_args:
                plans = [([*args, *track_args], duration, suffix) for args, duration, suffix in plans]

    destination.mkdir(parents=True, exist_ok=True)
    outputs = []
    with tempfile.TemporaryDirectory(dir=destination, prefix=".formatlas-media-") as folder:
        stage = Path(folder)
        motion_input = None
        motion_duration = clip if clip is not None else (infos[0].duration if motion else 0)
        preparation = 0.55 if edits.reverse else 0.25 if picture_rows else 0
        stabilization = (0.2 if edits.reverse else 0.45) if motion else 0
        if grouped:
            pictures = {}
            inputs = paths
            if picture_rows:
                pictures = _prepare_join_pictures(
                    paths, infos, options, picture_rows, stage, lambda fraction: progress(fraction * preparation), cancelled,
                )
            if options.intro:
                if not infos[0].video_size:
                    raise MediaError(tr("Giriş kartı eklemek için görüntü içeren bir kaynak seçin."))
                size = tuple(side + side % 2 for side in infos[0].video_size)
                intro_path = stage / "intro.png"
                try:
                    stage_intro(options.intro, intro_path, size)
                except (OSError, ValueError) as error:
                    raise MediaError(str(error)) from error
                rate = _join_rate(options)
                frames = max(1, round(options.intro.duration * rate))
                pictures = {position + 1: entry for position, entry in pictures.items()}
                pictures[0] = (intro_path.name, frames)
                infos.insert(0, MediaInfo(frames / rate, size, False))
                inputs = [intro_path, *paths]
            durations = [info.duration for info in infos]
            length = {"join": sum, "mix": max, "mux": min}[operation](durations) + sum(options.join_gaps)
            if options.mux_loop:
                if any(not math.isfinite(seconds) or seconds <= 0 for seconds in durations):
                    raise MediaError(tr("Yineleme için iki kaynağın da süresi okunabilmeli."))
                length = durations[0 if options.mux_loop == "audio" else 1]
            elif operation == "mux" and options.tracks.mux_keep_source_audio and infos[0].has_audio:
                length = infos[0].duration
            suffix = {"join": "-birlesik", "mix": "-karisim", "mux": "-sesli"}[operation]
            if options.join_copy:
                manifest = stage / "birlesim.ffconcat"
                try:
                    write_join_manifest(paths, inspections, manifest)
                except ValueError as error:
                    raise MediaError(str(error)) from error
                whitelist = (*_INPUT_FLAGS[:-1], f"concat,hls,{_INPUT_FLAGS[-1]}")
                mapping = ["-map", "0:a"] if fmt in COPY_AUDIO_FORMATS else ["-map", "0:V", "-map", "0:a?", "-map", "0:s?"]
                tags = [argument for track in infos[0].tracks if fmt in COPY_VIDEO_FORMATS or track.kind == "audio"
                        for argument in track.metadata_args(track.ordinal - 1, fmt)]
                args = [*whitelist, "-f", "concat", "-safe", "0", "-i", str(manifest), *mapping,
                        "-c", "copy", *tags, *_copy_format_args(fmt)]
            else:
                args = _combined_args(inputs, infos, options, pictures=pictures, duration=length)
            plans = [(args, length, suffix)]
        if edits.reverse:
            info = infos[0]
            source_args = _source_args(paths[0], options.start if clip is not None else 0, duration=clip)

            def run_reverse(args, output, duration, report, **kwargs):
                _run(ffmpeg, args, output, duration, report, cancelled, **kwargs)

            try:
                reversed_input = prepare_reverse(
                    source_args, info, clip if clip is not None else info.duration, stage / "reverse", ffprobe, run_reverse,
                    lambda fraction: progress(fraction * preparation), cancelled, video=fmt in VIDEO_FORMATS,
                    audio=info.has_audio and fmt != "gif" and not options.encoding.mute,
                )
            except ReverseCancelled as error:
                raise MediaCancelled(str(error)) from error
            except ReverseError as error:
                raise MediaError(str(error)) from error
            args, duration = _edited_args(paths[0], info, options, clip=None, reversed_input=reversed_input)
            plans = [(args, duration, plans[0][2] + "-ters")]
            motion_input = reversed_input.args
            motion_duration = reversed_input.duration
        if motion:
            start = options.start if clip is not None else 0
            detection = edits.detection_filter
            if motion_input is None and clip is not None:
                detection = f"trim=duration={clip:.9g},setpts=PTS-STARTPTS,{detection}"
            inputs = motion_input if motion_input is not None else _source_args(paths[0], start, duration=clip)
            args = [*inputs, "-map", "0:V:0", "-an", "-vf", detection, "-f", "null"]
            _run(ffmpeg, args, stage / MOTION_FILE, motion_duration,
                 lambda fraction: progress(preparation + fraction * stabilization), cancelled,
                 discard_output=True, motion_analysis=True)
            if not (stage / MOTION_FILE).is_file():
                raise MediaError(tr("Videonun hareket bilgisi çıkarılamadı."))
        if operation == "watermark":
            try:
                stage_watermark(options.watermark, stage / "watermark.png")
            except (OSError, ValueError, Image.DecompressionBombError) as error:
                raise MediaError(tr("Filigran görseli okunamadı. {error}", error=error)) from error
        if operation == "subtitles":
            subtitle_path = stage / options.subtitle.staged_name
            if options.subtitle.source is None:
                try:
                    _run(
                        ffmpeg, _source_args(paths[0]) + ["-map", f"0:s:{options.subtitle.stream_index}", "-c:s", "ass"],
                        subtitle_path, 0, progress, cancelled,
                    )
                except MediaCancelled:
                    raise
                except MediaError as error:
                    raise MediaError(tr("Seçilen gömülü metin altyazısı okunamadı.")) from error
            else:
                try:
                    stage_subtitle(options.subtitle, subtitle_path)
                except (OSError, UnicodeError) as error:
                    raise MediaError(tr("Altyazı dosyası okunamadı.")) from error
        staged = _split_by_size(paths[0], infos[0], options, track_args, stage, ffmpeg, ffprobe, progress, cancelled) if size_split else []
        for index, (args, duration, suffix) in enumerate(plans):
            output = stage / f"{index}.{fmt}"
            if fmt == HLS_FORMAT:
                folder = stage / str(index)
                folder.mkdir()
                output = folder / "index.m3u8"
                args = [*args, *hls_output_args(folder, stage, options.hls_segment)]
            def encode_progress(fraction: float) -> None:
                value = (index + fraction) / len(plans)
                prepared = preparation + stabilization
                progress(prepared + (1 - prepared) * value)

            if maximum is not None:
                audio_tracks = 0 if options.encoding.mute else (
                    sum(track.kind == "audio" for track in infos[0].tracks) if options.tracks.all_audio else int(infos[0].has_audio)
                )
                if options.music:
                    audio_tracks = max(1, audio_tracks) if options.music.mix_with_source else 1
                _encode_to_limit(
                    ffmpeg, args, output, duration, options.encoding,
                    audio_tracks, maximum, encode_progress, cancelled, motion_analysis=motion, mixed_audio=options.music is not None,
                )
            else:
                _run(ffmpeg, args, output, duration, encode_progress, cancelled, workdir=stage, motion_analysis=motion)
            info = probe(output, ffprobe)
            if not info.has_audio and not info.video_size:
                raise MediaError(tr("Oluşturulan dosyada okunabilir ses veya görüntü bulunamadı."))
            staged.append((output, suffix))
        if cancelled():
            raise MediaCancelled(tr("İşlem durduruldu."))
        for output, suffix in staged:
            stem = _output_stem(paths[0], suffix, options.output_label)
            if fmt == HLS_FORMAT:
                folder = _publish_directory(output.parent, destination, f"{stem}-HLS")
                outputs.append(folder / output.name)
            else:
                outputs.append(_publish(output, destination, stem, f".{fmt}"))
    progress(1.0)
    return outputs
