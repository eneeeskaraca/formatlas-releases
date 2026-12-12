"""Output settings and FFmpeg arguments shared by media conversions."""

from __future__ import annotations

from dataclasses import dataclass

from .i18n import N_, tr

VIDEO_FORMATS = {
    "mp4": ("-c:v", "libx264", "-preset", "medium", "-crf", "21", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart"),
    "mkv": ("-c:v", "libx264", "-preset", "medium", "-crf", "21", "-c:a", "aac", "-b:a", "192k"),
    "mov": ("-c:v", "libx264", "-preset", "medium", "-crf", "21", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart"),
    "webm": ("-c:v", "libvpx-vp9", "-crf", "31", "-b:v", "0", "-c:a", "libopus", "-b:a", "160k"),
    "avi": ("-c:v", "mpeg4", "-q:v", "4", "-c:a", "libmp3lame", "-b:a", "192k"),
    "wmv": ("-c:v", "wmv2", "-b:v", "3M", "-c:a", "wmav2", "-b:a", "160k"),
    "mpg": ("-c:v", "mpeg2video", "-q:v", "4", "-r", "25", "-c:a", "mp2", "-b:a", "192k"),
    "3gp": ("-c:v", "mpeg4", "-q:v", "4", "-c:a", "aac", "-b:a", "96k"),
    "flv": ("-c:v", "flv", "-q:v", "5", "-c:a", "aac", "-b:a", "128k"),
    "swf": ("-c:v", "flv", "-q:v", "5", "-c:a", "libmp3lame", "-b:a", "128k", "-ar", "44100", "-f", "swf"),
    "rm": ("-c:v", "rv20", "-b:v", "1M", "-c:a", "ac3", "-b:a", "128k", "-f", "rm"),
    "ts": ("-c:v", "libx264", "-crf", "21", "-c:a", "aac", "-b:a", "192k", "-f", "mpegts"),
    "m2ts": ("-c:v", "libx264", "-crf", "21", "-c:a", "ac3", "-b:a", "192k", "-f", "mpegts", "-mpegts_m2ts_mode", "1"),
    "mts": ("-c:v", "libx264", "-crf", "21", "-c:a", "ac3", "-b:a", "192k", "-f", "mpegts", "-mpegts_m2ts_mode", "1"),
    "ogv": ("-c:v", "libtheora", "-q:v", "7", "-c:a", "libvorbis", "-q:a", "5", "-f", "ogg"),
    "gif": ("-c:v", "gif", "-an", "-loop", "0"),
    "m3u8": ("-c:v", "libx264", "-preset", "medium", "-crf", "21", "-c:a", "aac", "-b:a", "192k"),
}
VIDEO_INPUTS = frozenset(VIDEO_FORMATS) | {
    "rmvb", "asf", "mpeg", "mpe", "m2v", "vob", "m4v", "3g2", "f4v", "bik",
}
AUDIO_FORMATS = {
    "mp3": ("-c:a", "libmp3lame", "-q:a", "2"),
    "m4a": ("-c:a", "aac", "-b:a", "192k"),
    "mka": ("-c:a", "flac"),
    "aac": ("-c:a", "aac", "-b:a", "192k"),
    "wav": ("-c:a", "pcm_s16le"),
    "flac": ("-c:a", "flac"),
    "ogg": ("-c:a", "libvorbis", "-q:a", "5"),
    "opus": ("-c:a", "libopus", "-b:a", "160k"),
    "wma": ("-c:a", "wmav2", "-b:a", "192k"),
    "amr": ("-c:a", "libopencore_amrnb", "-b:a", "12.2k", "-ar", "8000", "-ac", "1"),
    "ac3": ("-c:a", "ac3", "-b:a", "192k"),
    "dts": ("-c:a", "dca", "-strict", "-2", "-b:a", "768k", "-ar", "48000"),
    "mmf": ("-c:a", "adpcm_yamaha", "-ar", "8000", "-ac", "1", "-f", "mmf"),
    "mp2": ("-c:a", "mp2", "-b:a", "192k"),
    "m4r": ("-c:a", "aac", "-b:a", "192k", "-f", "ipod"),
    "wv": ("-c:a", "wavpack"),
}
AUDIO_CODEC_LABELS = {"alac": N_("ALAC (kayıpsız)")}
AUDIO_CODECS = {"m4a": ("alac",)}
AUDIO_CHANNEL_LAYOUTS = {1: "mono", 2: "stereo", 6: "5.1", 8: "7.1"}
SAMPLE_FORMAT_LABELS = {
    "u8": N_("8 bit PCM"), "s16": N_("16 bit PCM"), "s24": N_("24 bit PCM"), "s32": N_("32 bit PCM"),
    "f32": N_("32 bit kayan nokta"), "f64": N_("64 bit kayan nokta"),
}
_WAV_SAMPLE_CODECS = {"u8": "pcm_u8", "s16": "pcm_s16le", "s24": "pcm_s24le", "s32": "pcm_s32le",
                      "f32": "pcm_f32le", "f64": "pcm_f64le"}
STREAM_COPY_OPERATIONS = frozenset({"fasttrim", "mux", "recover"})
CODEC_LABELS = {
    "h264": "H.264 / AVC", "hevc": "H.265 / HEVC", "vvc": "H.266 / VVC",
    "av1": "AV1", "vp8": "VP8", "vp9": "VP9", "mpeg4": "MPEG-4",
}
VIDEO_CODECS = {
    "mp4": ("h264", "hevc", "vvc", "av1", "mpeg4"),
    "mkv": ("h264", "hevc", "vvc", "av1", "vp9", "mpeg4"),
    "mov": ("h264", "hevc", "mpeg4"),
    "webm": ("vp9", "vp8", "av1"),
    "flv": ("h264", "hevc", "vp9", "av1"),
    "ts": ("h264", "hevc"), "m2ts": ("h264", "hevc"), "mts": ("h264", "hevc"),
    "m3u8": ("h264",),
}
_CODECS = {
    "h264": ("-c:v", "libx264", "-preset", "medium", "-crf", "21"),
    "hevc": ("-c:v", "libx265", "-preset", "medium", "-crf", "25"),
    "vvc": ("-c:v", "libvvenc", "-preset", "fast", "-qp", "30", "-pix_fmt", "yuv420p10le"),
    "av1": ("-c:v", "libsvtav1", "-preset", "8", "-crf", "33"),
    "vp8": ("-c:v", "libvpx", "-crf", "22", "-b:v", "0"),
    "vp9": ("-c:v", "libvpx-vp9", "-crf", "31", "-b:v", "0"),
    "mpeg4": ("-c:v", "mpeg4", "-q:v", "4"),
}
QUALITY_OPTIONS = {"high": N_("Yüksek kalite"), "normal": N_("Dengeli"), "small": N_("Küçük dosya")}
FRAME_MODES = {
    "fit": N_("Oranı koru"), "pad-black": N_("Siyah kenarlık"), "pad-white": N_("Beyaz kenarlık"),
    "crop": N_("Ortadan kırp"), "stretch": N_("Ölçülere esnet"),
}
HARDWARE_BACKENDS = {
    "nvenc": "NVIDIA NVENC", "qsv": "Intel Quick Sync", "amf": "AMD AMF", "mf": "Windows Media Foundation",
}
_QUALITY_BY_ENCODER = {
    "libx264": ("-crf", (17, 22, 28)), "libx265": ("-crf", (20, 25, 31)),
    "libvvenc": ("-qp", (23, 30, 37)), "libsvtav1": ("-crf", (25, 33, 42)),
    "libvpx": ("-crf", (14, 22, 33)), "libvpx-vp9": ("-crf", (23, 31, 42)),
    "mpeg4": ("-q:v", (2, 4, 8)), "mpeg2video": ("-q:v", (2, 4, 8)),
    "flv": ("-q:v", (2, 5, 9)), "libtheora": ("-q:v", (9, 7, 4)),
    "wmv2": ("-b:v", ("5M", "3M", "1M")), "rv20": ("-b:v", ("2M", "1M", "500k")),
}
DEVICE_PROFILES = {
    "iphone": (N_("iPhone ve iPad"), (1920, 1080), "h264", "high", "4.0", "48000", "192k"),
    "ipod": ("iPod", (640, 480), "h264", "baseline", "3.0", "44100", "128k"),
    "psp": ("PlayStation Portable", (480, 272), "h264", "main", "3.0", "44100", "128k"),
    "blackberry": ("BlackBerry", (480, 360), "mpeg4", None, None, "44100", "96k"),
    "zune": ("Zune", (320, 240), "h264", "baseline", "2.1", "44100", "128k"),
}
_PROFILE_MAX_KBPS = {"iphone": 16_000, "ipod": 1500, "psp": 1500, "blackberry": 1600, "zune": 1250}
_VIDEO_FLAGS = ("-c:v", "-b:v", "-preset", "-crf", "-q:v", "-qp", "-pix_fmt")
_FIXED_BITRATE_AUDIO = {"pcm_s16le", "flac", "alac", "libopencore_amrnb", "adpcm_yamaha", "wavpack"}
_AUDIO_RATES = {
    "libmp3lame": (8000, 11025, 12000, 16000, 22050, 24000, 32000, 44100, 48000),
    "libopus": (8000, 12000, 16000, 24000, 48000),
    "wmav2": (22050, 32000, 44100, 48000),
    "libopencore_amrnb": (8000,), "adpcm_yamaha": (4000, 8000, 11025, 22050, 44100),
    "ac3": (32000, 44100, 48000), "dca": (32000, 44100, 48000), "mp2": (16000, 22050, 24000, 32000, 44100, 48000),
}


def replace_flags(args: list[str], remove: tuple[str, ...], replacement: tuple[str, ...] = ()) -> list[str]:
    """Replace options in an argument sequence made of flag and value pairs."""
    result = [item for flag, value in zip(args[::2], args[1::2]) if flag not in remove for item in (flag, value)]
    result.extend(replacement)
    return result


def _encoder(fmt: str, stream: str) -> str:
    args = AUDIO_FORMATS.get(fmt) or VIDEO_FORMATS[fmt]
    flag = f"-c:{stream}"
    return args[args.index(flag) + 1] if flag in args else ""


def _default_video_codec(fmt: str) -> str | None:
    encoder = _encoder(fmt, "v")
    return next((key for key, flags in _CODECS.items() if flags[1] == encoder), None)


def hardware_backends(fmt: str, codec: str | None) -> tuple[str, ...]:
    if fmt not in VIDEO_FORMATS:
        return ()
    chosen = codec or _default_video_codec(fmt)
    return tuple(HARDWARE_BACKENDS) if chosen in ("h264", "hevc", "av1") else ()


def audio_adjustments(fmt: str, codec: str | None = None) -> tuple[bool, tuple[int, ...], tuple[int, ...]]:
    encoder = codec or _encoder(fmt, "a")
    rates = _AUDIO_RATES.get(encoder, (22050, 32000, 44100, 48000, 96000))
    if encoder in ("libopencore_amrnb", "adpcm_yamaha"):
        channels = (1,)
    elif encoder in ("libmp3lame", "wmav2", "mp2", "libvorbis"):
        channels = (1, 2)
    elif encoder in ("ac3", "dca"):
        channels = (1, 2, 6)
    else:
        channels = tuple(AUDIO_CHANNEL_LAYOUTS)
    return bool(encoder) and encoder not in _FIXED_BITRATE_AUDIO, rates, channels


def audio_sample_formats(fmt: str, codec: str | None = None) -> tuple[str, ...]:
    if fmt == "wav":
        return tuple(_WAV_SAMPLE_CODECS)
    if fmt == "wv":
        return ("u8", "s16", "s24", "s32", "f32")
    if fmt in ("flac", "mka") or codec == "alac":
        return ("s16", "s24")
    return ()


@dataclass(frozen=True)
class EncodingOptions:
    codec: str | None = None
    quality: str | None = None
    size: tuple[int, int] | None = None
    frame_rate: float | None = None
    video_kbps: int | None = None
    audio_kbps: int | None = None
    sample_rate: int | None = None
    channels: int | None = None
    volume: float = 1.0
    mute: bool = False
    profile: str | None = None
    limit_mib: float | None = None
    hardware: str | None = None
    audio_codec: str | None = None
    sample_format: str | None = None
    keyframe_interval: int | None = None
    limit_percent: int | None = None
    frame_mode: str = "fit"

    def validate(self, fmt: str, operation: str) -> None:
        if operation in STREAM_COPY_OPERATIONS:
            if self != EncodingOptions():
                raise ValueError(tr("Bu işlem akışları yeniden kodlamadan aktarır."))
            return
        if self.profile and (fmt != "mp4" or self.profile not in DEVICE_PROFILES):
            raise ValueError(tr("Cihaz profili için MP4 biçimini seçin."))
        if self.codec and self.codec not in VIDEO_CODECS.get(fmt, ()):
            raise ValueError(tr("Seçilen video kodlayıcı bu çıktı biçimine uygun değil."))
        if self.audio_codec is not None and self.audio_codec not in AUDIO_CODECS.get(fmt, ()):
            raise ValueError(tr("Seçilen ses kodlayıcı bu çıktı biçimine uygun değil."))
        if self.sample_format is not None and self.sample_format not in audio_sample_formats(fmt, self.audio_codec):
            raise ValueError(tr("Seçilen örnek biçimi bu ses kodlayıcıya uygun değil."))
        if self.keyframe_interval is not None and (
            fmt not in VIDEO_FORMATS or fmt == "gif" or not 1 <= self.keyframe_interval <= 100_000
        ):
            raise ValueError(tr("Ana kare aralığı 1 ile 100.000 kare arasında olmalı ve bir video kodlayıcı kullanılmalı."))
        if self.hardware and self.hardware not in hardware_backends(fmt, self.codec):
            raise ValueError(tr("Donanım kodlaması için uyumlu bir H.264, HEVC veya AV1 çıkışı seçin."))
        if self.quality and (fmt not in VIDEO_FORMATS or fmt == "gif" or self.quality not in QUALITY_OPTIONS):
            raise ValueError(tr("Geçerli bir video kalite ayarı seçin."))
        if self.size and (fmt not in VIDEO_FORMATS or len(self.size) != 2 or any(not 2 <= side <= 8192 for side in self.size)):
            raise ValueError(tr("Video genişliği ve yüksekliği 2 ile 8192 piksel arasında olmalı."))
        if self.frame_mode not in FRAME_MODES:
            raise ValueError(tr("Geçerli bir çerçeve yerleşimi seçin."))
        if self.frame_mode != "fit" and (not self.size or any(side % 2 for side in self.size)):
            raise ValueError(tr("Sabit çerçeve için genişlik ve yüksekliği çift piksel değerleriyle girin."))
        if self.frame_rate is not None and (fmt not in VIDEO_FORMATS or not 1 <= self.frame_rate <= 240):
            raise ValueError(tr("Kare hızı 1 ile 240 FPS arasında olmalı."))
        if self.video_kbps is not None and (fmt not in VIDEO_FORMATS or fmt == "gif" or not 32 <= self.video_kbps <= 100_000):
            raise ValueError(tr("Video bit hızı 32 ile 100.000 kb/sn arasında olmalı."))
        if self.mute and fmt in AUDIO_FORMATS:
            raise ValueError(tr("Sessiz çıktı için bir video biçimi seçin."))
        if fmt == "gif" and (self.audio_kbps or self.sample_rate or self.channels or self.volume != 1.0):
            raise ValueError(tr("GIF çıktısında video kareleri bulunur. Ses ayarları için bir medya biçimi seçin."))
        if not 0 <= self.volume <= 5:
            raise ValueError(tr("Ses seviyesi %0 ile %500 arasında olmalı."))
        can_set_bitrate, rates, channels = audio_adjustments(fmt, self.audio_codec)
        if self.audio_kbps is not None and (not can_set_bitrate or not 16 <= self.audio_kbps <= 1536):
            raise ValueError(tr("Bu biçimde seçilen ses bit hızı kullanılamıyor."))
        if self.sample_rate is not None and self.sample_rate not in rates:
            raise ValueError(tr("Seçilen örnekleme hızı ses kodlayıcıya uygun değil."))
        if self.channels is not None and self.channels not in channels:
            raise ValueError(tr("Seçilen kanal düzeni ses kodlayıcıya uygun değil."))
        if self.limit_mib is not None and self.limit_percent is not None:
            raise ValueError(tr("Boyut sınırını MiB ya da kaynak yüzdesi olarak girin."))
        if self.limit_mib is not None and not 0.01 <= self.limit_mib <= 100_000:
            raise ValueError(tr("Video boyutu sınırı 0,01 ile 100.000 MiB arasında olmalı."))
        if self.limit_percent is not None and not 1 <= self.limit_percent <= 100:
            raise ValueError(tr("Kaynağa göre boyut sınırı %1 ile %100 arasında olmalı."))
        if (self.limit_mib is not None or self.limit_percent is not None) and (
            operation not in ("convert", "trim") or fmt not in ("mp4", "mkv") or self.codec not in (None, "h264")
            or self.profile is not None or self.hardware is not None
        ):
            raise ValueError(tr("Boyut sınırı için işlemciyle H.264 kodlanan MP4 veya MKV çıktısında Dönüştür ya da Kes işlemini seçin."))
        if self.profile and self != EncodingOptions(profile=self.profile):
            raise ValueError(tr("Cihaz profili kendi görüntü ve ses ayarlarını kullanır."))


def _scale_filter(size: tuple[int, int], mode: str = "fit") -> str:
    width, height = size
    if mode == "fit":
        return (
            f"scale=w='min(iw,{width})':h='min(ih,{height})':force_original_aspect_ratio=decrease:"
            "force_divisible_by=2:reset_sar=1"
        )
    scale = f"scale=w={width}:h={height}"
    if mode == "stretch":
        return f"{scale}:reset_sar=1"
    if mode == "crop":
        return (
            f"crop=w='max(1,min(iw,ih*{width}/{height}/sar))':h='max(1,min(ih,iw*{height}/{width}*sar))':exact=1,"
            f"{scale}:reset_sar=1"
        )
    color = "white" if mode == "pad-white" else "black"
    return (
        f"{scale}:force_original_aspect_ratio=decrease:force_divisible_by=2:reset_sar=1,"
        f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color={color}"
    )


def video_filters(fmt: str, settings: EncodingOptions, initial_filter: str = "") -> list[str]:
    filters = [initial_filter] if initial_filter else []
    profile = DEVICE_PROFILES.get(settings.profile)
    size = profile[1] if profile else settings.size
    if size:
        filters.append(_scale_filter(size, settings.frame_mode))
    fps = 30 if profile else settings.frame_rate
    if fps is None and fmt == "gif":
        fps = 12
    if fps is not None:
        filters.append(f"fps={fps:g}")
    if fmt != "gif":
        pixels = "yuv420p10le" if settings.codec == "vvc" else "yuv420p"
        filters.extend(("pad=ceil(iw/2)*2:ceil(ih/2)*2", f"format={pixels}"))
    return filters


def gif_palette(video: str, output: str) -> str:
    return f"{video}split[gif_original][gif_colors];[gif_colors]palettegen[gif_palette];[gif_original][gif_palette]paletteuse{output}"


def _hardware_flags(codec: str, settings: EncodingOptions) -> tuple[str, ...]:
    backend = settings.hardware
    quality = tuple(QUALITY_OPTIONS).index(settings.quality or "normal")
    quantizers = {"h264": (17, 22, 28), "hevc": (19, 24, 30), "av1": (21, 28, 36)}
    quantizer = str(quantizers[codec][quality])
    bitrate = ("-b:v", f"{settings.video_kbps}k") if settings.video_kbps else ()
    prefix = ("-c:v", f"{codec}_{backend}")
    if backend == "nvenc":
        rate = bitrate or ("-cq", quantizer, "-b:v", "0")
        return (*prefix, "-preset", "p5", "-rc", "vbr", *rate)
    if backend == "qsv":
        return (*prefix, "-pix_fmt", "nv12", "-preset", "medium", *(bitrate or ("-global_quality", quantizer)))
    if backend == "amf":
        rate = ("-rc", "vbr_peak", *bitrate) if bitrate else ("-rc", "qvbr", "-qvbr_quality_level", quantizer)
        return (*prefix, "-pix_fmt", "nv12", "-quality", "balanced", *rate)
    mf_quality = str((82, 65, 46)[quality])
    return (*prefix, "-pix_fmt", "nv12", "-hw_encoding", "1", *(bitrate or ("-rate_control", "quality", "-quality", mf_quality)))


def encoder_flags(fmt: str, settings: EncodingOptions) -> list[str]:
    flags = list(AUDIO_FORMATS.get(fmt) or VIDEO_FORMATS[fmt])
    if fmt == "gif":
        return flags
    if fmt in VIDEO_FORMATS:
        profile = DEVICE_PROFILES.get(settings.profile)
        codec = profile[2] if profile else settings.codec
        if settings.hardware and not codec:
            codec = _default_video_codec(fmt)
        if codec:
            parameters = _hardware_flags(codec, settings) if settings.hardware else _CODECS[codec]
            flags = replace_flags(flags, _VIDEO_FLAGS, parameters)
            if codec == "hevc" and fmt in ("mp4", "mov"):
                flags.extend(("-tag:v", "hvc1"))
        if profile:
            flags = replace_flags(flags, ("-ar", "-ac", "-b:a"), ("-ar", profile[5], "-ac", "2", "-b:a", profile[6]))
            maximum = _PROFILE_MAX_KBPS[settings.profile]
            flags.extend(("-maxrate", f"{maximum}k", "-bufsize", f"{maximum * 2}k"))
            if profile[3]:
                flags.extend(("-profile:v", profile[3], "-level:v", profile[4]))
            if settings.profile == "psp":
                flags.extend(("-f", "psp"))
        if settings.frame_rate is not None:
            flags = replace_flags(flags, ("-r",))
        if settings.quality and not settings.hardware:
            encoder = flags[flags.index("-c:v") + 1]
            flag, levels = _QUALITY_BY_ENCODER[encoder]
            value = levels[tuple(QUALITY_OPTIONS).index(settings.quality)]
            flags = replace_flags(flags, (flag,), (flag, str(value)))
        if settings.video_kbps is not None and not settings.hardware:
            flags = replace_flags(flags, ("-crf", "-q:v", "-qp", "-b:v"), ("-b:v", f"{settings.video_kbps}k"))
        if settings.keyframe_interval is not None:
            flags.extend(("-g", str(settings.keyframe_interval)))
    if settings.audio_codec:
        flags = replace_flags(flags, ("-c:a", "-q:a", "-b:a"), ("-c:a", settings.audio_codec))
    if settings.sample_format:
        sample = settings.sample_format
        if fmt == "wav":
            flags = replace_flags(flags, ("-c:a",), ("-c:a", _WAV_SAMPLE_CODECS[sample]))
        else:
            packed = {"s24": "s32", "f32": "flt"}.get(sample, sample)
            planar = fmt == "wv" or settings.audio_codec == "alac"
            flags.extend(("-sample_fmt:a", packed + ("p" if planar else "")))
            if sample in ("s24", "s32"):
                flags.extend(("-bits_per_raw_sample:a", sample[1:]))
    if settings.audio_kbps is not None:
        flags = replace_flags(flags, ("-q:a", "-b:a"), ("-b:a", f"{settings.audio_kbps}k"))
    if settings.sample_rate is not None:
        flags = replace_flags(flags, ("-ar",), ("-ar", str(settings.sample_rate)))
    if settings.channels is not None:
        flags = replace_flags(flags, ("-ac",), ("-ac", str(settings.channels)))
    if settings.mute:
        flags.append("-an")
    elif settings.volume != 1.0:
        flags.extend(("-af", f"volume={settings.volume:g}"))
    return flags
