from __future__ import annotations

import argparse
import sys
from dataclasses import replace
from pathlib import Path


def _init_cli_language() -> None:
    from PySide6.QtCore import QSettings

    from .i18n import apply_language

    apply_language(QSettings("Formatlas", "Formatlas"))


def media_cli() -> int:
    _init_cli_language()
    from .i18n import tr
    from .media import (
        BATCH_OPERATIONS, MEDIA_OPERATIONS, MediaError, MediaOptions, background_music_choices, media_formats, process_media,
    )
    from .media_encoding import (
        AUDIO_CODEC_LABELS, CODEC_LABELS, DEVICE_PROFILES, FRAME_MODES, HARDWARE_BACKENDS, QUALITY_OPTIONS, SAMPLE_FORMAT_LABELS,
        EncodingOptions,
    )
    from .media_effects import WATERMARK_POSITIONS, MusicOptions, SubtitleOptions, WatermarkOptions
    from .media_filters import COLOR_STYLES, EditOptions, VideoColorOptions
    from .media_pictures import FrameExportOptions, IntroOptions, PictureVideoOptions
    from .media_hls import HLS_SEGMENT_SECONDS
    from .media_tags import EDITABLE_TAGS, MediaTagOptions
    from .media_tracks import TRACK_LABELS, TrackOptions

    def tag_pair(raw: str) -> tuple[str, str]:
        key, separator, value = raw.partition("=")
        if not separator or key not in EDITABLE_TAGS:
            raise argparse.ArgumentTypeError(
                tr("Etiketi AD=DEĞER biçiminde girin. Geçerli adlar: {tags}.", tags=", ".join(EDITABLE_TAGS))
            )
        return key, value

    parser = argparse.ArgumentParser(description=tr("Formatlas video ve ses araçları"))
    parser.add_argument("--media", required=True, choices=MEDIA_OPERATIONS)
    parser.add_argument("files", nargs="+", type=Path)
    parser.add_argument("--format", required=True)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--start", type=float, default=0, metavar=tr("SN"))
    parser.add_argument("--end", type=float, metavar=tr("SN"))
    parser.add_argument("--segment", type=float, default=60, metavar=tr("SN"))
    parser.add_argument("--segment-mib", type=float, metavar="MiB")
    parser.add_argument("--hls-segment", type=float, default=HLS_SEGMENT_SECONDS, metavar=tr("SN"))
    parser.add_argument("--region", type=int, nargs=4, metavar=(tr("SOL"), tr("ÜST"), tr("GENİŞLİK"), tr("YÜKSEKLİK")))
    parser.add_argument("--extra-region", action="append", type=int, nargs=4, metavar=(tr("SOL"), tr("ÜST"), tr("GENİŞLİK"), tr("YÜKSEKLİK")))
    parser.add_argument("--blur-strength", type=float, default=8)
    parser.add_argument("--codec", choices=CODEC_LABELS)
    parser.add_argument("--audio-codec", choices=AUDIO_CODEC_LABELS)
    parser.add_argument("--quality", choices=QUALITY_OPTIONS)
    parser.add_argument("--size", type=int, nargs=2, metavar=(tr("GENİŞLİK"), tr("YÜKSEKLİK")))
    parser.add_argument("--frame-layout", choices=FRAME_MODES, default="fit")
    parser.add_argument("--fps", type=float)
    parser.add_argument("--video-kbps", type=int)
    parser.add_argument("--audio-kbps", type=int)
    parser.add_argument("--sample-rate", type=int)
    parser.add_argument("--sample-format", choices=SAMPLE_FORMAT_LABELS)
    parser.add_argument("--keyframe-interval", type=int, metavar=tr("KARE"))
    parser.add_argument("--channels", type=int)
    parser.add_argument("--volume", type=float, default=100, metavar=tr("YÜZDE"))
    parser.add_argument("--mute", action="store_true")
    parser.add_argument("--device-profile", choices=DEVICE_PROFILES)
    parser.add_argument("--hardware", choices=HARDWARE_BACKENDS)
    parser.add_argument("--limit-mib", type=float)
    parser.add_argument("--limit-percent", type=int, metavar=tr("YÜZDE"))
    parser.add_argument("--watermark", type=Path)
    parser.add_argument("--watermark-position", choices=WATERMARK_POSITIONS, default="bottom-right")
    parser.add_argument("--watermark-width", type=int, default=20, metavar=tr("YÜZDE"))
    parser.add_argument("--watermark-opacity", type=int, default=100, metavar=tr("YÜZDE"))
    parser.add_argument("--watermark-inset", type=int, default=12, metavar="PX")
    parser.add_argument("--watermark-offset", nargs=2, type=float, metavar=("X", "Y"),
                        help=tr("Filigranın hareket edebildiği mesafenin soldan ve üstten yüzdesi"))
    parser.add_argument("--subtitle", type=Path)
    parser.add_argument("--subtitle-stream", type=int, default=1)
    parser.add_argument("--subtitle-track", action="store_true", help=tr("Görüntüye işlemek yerine seçilebilir altyazı ekle"))
    parser.add_argument("--subtitle-font-size", type=int)
    parser.add_argument("--subtitle-color")
    parser.add_argument("--subtitle-outline-color")
    parser.add_argument("--subtitle-outline-size", type=float)
    parser.add_argument("--speed", type=float, default=1)
    parser.add_argument("--stabilize", type=int, choices=range(4), default=0)
    parser.add_argument("--video-denoise", type=int, choices=range(4), default=0)
    parser.add_argument("--color-style", choices=COLOR_STYLES, default="original")
    parser.add_argument("--brightness", type=float, default=0, metavar=tr("YÜZDE"))
    parser.add_argument("--contrast", type=float, default=100, metavar=tr("YÜZDE"))
    parser.add_argument("--saturation", type=float, default=100, metavar=tr("YÜZDE"))
    parser.add_argument("--gamma", type=float, default=1)
    parser.add_argument("--sharpness", type=float, default=0, metavar=tr("YÜZDE"))
    parser.add_argument("--audio-denoise", type=int, choices=range(4), default=0)
    parser.add_argument("--rotate", type=int, choices=(0, 90, 180, 270), default=0)
    parser.add_argument("--flip-horizontal", action="store_true")
    parser.add_argument("--flip-vertical", action="store_true")
    parser.add_argument("--fade-in", type=float, default=0, metavar=tr("SN"))
    parser.add_argument("--fade-out", type=float, default=0, metavar=tr("SN"))
    parser.add_argument("--echo", action="store_true")
    parser.add_argument("--reverse", action="store_true")
    parser.add_argument("--frame-mode", choices=("single", "interval", "all"), default="single")
    parser.add_argument("--frame-interval", type=float, default=1)
    parser.add_argument("--frame-quality", type=int, default=94)
    parser.add_argument("--slide-seconds", type=float, default=1, help=tr("0 = her görsel bir kare"))
    parser.add_argument("--soundtrack", type=Path)
    music_source = parser.add_mutually_exclusive_group()
    music_source.add_argument("--background-music", type=Path)
    music_source.add_argument("--background-music-folder", type=Path)
    parser.add_argument("--music-volume", type=float, default=25, metavar=tr("YÜZDE"))
    parser.add_argument("--music-only", action="store_true")
    parser.add_argument("--loop-music", action="store_true")
    parser.add_argument("--intro-title", default="")
    parser.add_argument("--intro-author", default="")
    parser.add_argument("--intro-seconds", type=float, default=2.5)
    parser.add_argument("--join-copy", action="store_true")
    parser.add_argument("--join-gap", type=float, action="append", metavar=tr("SN"),
                        help=tr("Son parça dışındaki her ses dosyasından sonra eklenecek sessizlik süresi"))
    parser.add_argument("--mux-loop", choices=("audio", "video"))
    parser.add_argument("--midi-soundfont", type=Path)
    parser.add_argument("--audio-track", type=int, metavar=tr("NUMARA"))
    parser.add_argument("--keep-all-audio", action="store_true")
    parser.add_argument("--keep-subtitles", action="store_true")
    parser.add_argument("--mux-keep-source-audio", action="store_true")
    parser.add_argument("--stream-kind", action="append", choices=TRACK_LABELS)
    parser.add_argument("--stream-index", type=int, action="append", help=tr("FFprobe’un sıfır tabanlı kanal numarası"))
    parser.add_argument("--tag", type=tag_pair, action="append", metavar=tr("AD=DEĞER"))
    parser.add_argument("--clear-tags", action="store_true")
    parser.add_argument("--cover-image", type=Path)
    parser.add_argument("--remove-cover", action="store_true")
    parser.add_argument("--four-stems", action="store_true")
    args = parser.parse_args()
    fmt = args.format.lower()
    if fmt not in media_formats(args.media):
        parser.error(tr("Geçerli çıktı biçimleri: {formats}.", formats=", ".join(media_formats(args.media))))
    groups = [[path] for path in args.files] if args.media in BATCH_OPERATIONS else [args.files]
    background = args.background_music or args.background_music_folder
    try:
        watermark_offset = tuple(value / 100 for value in args.watermark_offset) if args.watermark_offset is not None else None
        watermark = WatermarkOptions(
            args.watermark, args.watermark_position, args.watermark_width, args.watermark_opacity, args.watermark_inset,
            watermark_offset,
        ) if args.watermark else None
        subtitle = SubtitleOptions(
            args.subtitle, args.subtitle_stream - 1, not args.subtitle_track, args.subtitle_font_size,
            args.subtitle_color, args.subtitle_outline_color, args.subtitle_outline_size,
        ) if args.media == "subtitles" else None
        options = MediaOptions(
            args.media, fmt, args.output or args.files[0].parent / "Formatlas",
            start=args.start, end=args.end, segment=args.segment, region=tuple(args.region) if args.region else None,
            encoding=EncodingOptions(
                codec=args.codec, quality=args.quality, size=tuple(args.size) if args.size else None, frame_rate=args.fps,
                video_kbps=args.video_kbps, audio_kbps=args.audio_kbps, sample_rate=args.sample_rate, channels=args.channels,
                volume=args.volume / 100, mute=args.mute, profile=args.device_profile, limit_mib=args.limit_mib,
                hardware=args.hardware, audio_codec=args.audio_codec, sample_format=args.sample_format,
                keyframe_interval=args.keyframe_interval,
                limit_percent=args.limit_percent,
                frame_mode=args.frame_layout,
            ),
            watermark=watermark, subtitle=subtitle,
            hls_segment=args.hls_segment,
            edits=EditOptions(
                speed=args.speed, stabilization=args.stabilize, video_denoise=args.video_denoise,
                audio_denoise=args.audio_denoise, rotate=args.rotate, flip_horizontal=args.flip_horizontal,
                flip_vertical=args.flip_vertical, fade_in=args.fade_in, fade_out=args.fade_out, echo=args.echo,
                reverse=args.reverse,
                color=VideoColorOptions(args.color_style, args.brightness / 100, args.contrast / 100,
                                       args.saturation / 100, args.gamma, args.sharpness / 100),
            ),
            frames=FrameExportOptions(args.frame_mode, args.start, args.end, args.frame_interval, args.frame_quality)
            if args.media == "frames" else FrameExportOptions(),
            picture_video=PictureVideoOptions(args.slide_seconds, args.soundtrack if args.media == "slideshow" else None)
            if args.media in ("slideshow", "join") else PictureVideoOptions(),
            tracks=TrackOptions(audio_number=args.audio_track, all_audio=args.keep_all_audio, keep_subtitles=args.keep_subtitles,
                                extract_kinds=tuple(args.stream_kind or TRACK_LABELS), extract_indices=tuple(args.stream_index or ()),
                                mux_keep_source_audio=args.mux_keep_source_audio),
            segment_mib=args.segment_mib,
            tags=MediaTagOptions(tuple(args.tag or ()), args.clear_tags, args.cover_image, args.remove_cover),
            four_stems=args.four_stems,
            additional_regions=tuple(tuple(region) for region in args.extra_region or ()), blur_strength=args.blur_strength,
            music=MusicOptions(background, args.music_volume / 100, not args.music_only, args.loop_music,
                               random_folder=args.background_music_folder is not None) if background else None,
            intro=IntroOptions(args.intro_title, args.intro_author, args.intro_seconds) if args.intro_title or args.intro_author else None,
            join_copy=args.join_copy,
            join_gaps=tuple(args.join_gap or ()),
            mux_loop=args.mux_loop,
            midi_soundfont=args.midi_soundfont,
        )
        choices = background_music_choices(args.background_music_folder, len(groups)) if args.background_music_folder else ()
    except (MediaError, OSError, ValueError) as error:
        parser.error(str(error))
    failures = 0
    for index, paths in enumerate(groups):
        task = options if args.output else replace(options, output_dir=paths[0].parent / "Formatlas")
        try:
            if choices:
                task = replace(task, music=replace(task.music, source=choices[index], random_folder=False))
            for result in process_media(paths, task):
                print(result)
        except (MediaError, OSError) as error:
            failures += 1
            print(tr("HATA  {name}: {error}", name=paths[0].name, error=error), file=sys.stderr)
    return int(bool(failures))


def main() -> int:
    if "--media" in sys.argv:
        _init_cli_language()
        return media_cli()
    if "--cli" not in sys.argv:
        from .app import main as launch
        return launch()

    _init_cli_language()
    from .converter import MIRRORS, OUTPUT_FORMATS, ROTATIONS, ConversionError, ConversionOptions, ResizeOptions, collect_files, convert_image
    from .i18n import tr, trn
    from .photo_adjustments import PhotoAdjustments
    from .svg import SVG_MODES

    parser = argparse.ArgumentParser(description=tr("Formatlas görsel dönüştürücü"))
    parser.add_argument("--cli", action="store_true")
    parser.add_argument("files", nargs="+", type=Path)
    parser.add_argument("--format", choices=[fmt.lower() for fmt in OUTPUT_FORMATS], default="jpg")
    parser.add_argument("--svg-mode", choices=SVG_MODES, help=tr("SVG yöntemi (varsayılan: exact)"))
    parser.add_argument("--output", type=Path)
    parser.add_argument("--quality", type=int, choices=range(1, 101), metavar="1-100", default=90)
    parser.add_argument("--max-kib", type=int, metavar="KiB")
    parser.add_argument("--keep-metadata", action="store_true")
    parser.add_argument("--width", type=int, metavar="PX", help=tr("Hedef genişlik; oran korunurken üst sınırdır"))
    parser.add_argument("--height", type=int, metavar="PX", help=tr("Hedef yükseklik; oran korunurken üst sınırdır"))
    parser.add_argument("--percent", type=int, metavar="1-1000", help=tr("Genişlik ve yüksekliği yüzde ile değiştir"))
    parser.add_argument("--stretch", action="store_true", help=tr("--width ve --height ölçülerine en-boy oranını korumadan getir"))
    parser.add_argument("--allow-upscale", action="store_true", help=tr("Orijinalden daha büyük ölçülere izin ver"))
    parser.add_argument("--rotate", choices=ROTATIONS, type=int, default=0, help=tr("Saat yönünde döndürme açısı"))
    parser.add_argument("--mirror", choices=MIRRORS, default="none", help=tr("Döndürmeden sonra aynalama yönü"))
    parser.add_argument("--auto-tone", action="store_true")
    parser.add_argument("--photo-brightness", type=float, default=100, metavar=tr("YÜZDE"))
    parser.add_argument("--photo-contrast", type=float, default=100, metavar=tr("YÜZDE"))
    parser.add_argument("--photo-saturation", type=float, default=100, metavar=tr("YÜZDE"))
    parser.add_argument("--photo-gamma", type=float, default=1)
    parser.add_argument("--photo-sharpness", type=float, default=100, metavar=tr("YÜZDE"))
    args = parser.parse_args()
    if args.svg_mode is not None and args.format != "svg":
        parser.error(tr("--svg-mode yalnızca --format svg ile kullanılır."))
    if args.percent is not None and (args.width is not None or args.height is not None):
        parser.error(tr("--percent, --width veya --height ile birlikte kullanılamaz."))
    mode = "percent" if args.percent is not None else "pixels" if args.width is not None or args.height is not None else "original"
    if args.stretch and mode != "pixels":
        parser.error(tr("--stretch için --width ve --height kullanın."))
    try:
        resize = ResizeOptions(mode, args.width, args.height, args.percent if args.percent is not None else 100, not args.stretch, not args.allow_upscale)
        options = ConversionOptions(
            args.format, args.output, args.quality, args.keep_metadata, resize, args.svg_mode or "exact",
            rotation=args.rotate, mirror=args.mirror,
            max_output_bytes=args.max_kib * 1024 if args.max_kib is not None else None,
            adjustments=PhotoAdjustments(args.auto_tone, args.photo_brightness / 100, args.photo_contrast / 100,
                                         args.photo_saturation / 100, args.photo_gamma, args.photo_sharpness / 100),
        )
    except ValueError as error:
        parser.error(str(error))
    try:
        files, ignored = collect_files(args.files)
    except OSError as error:
        parser.error(str(error))
    if not files:
        parser.error(tr("Desteklenen görsel bulunamadı."))
    failures = 0
    for source in files:
        try:
            result = convert_image(source, options)
            print(f"OK  {result.source.name} -> {result.destination} ({result.width} x {result.height} px)")
            if result.animation_preserved:
                print("    " + tr("Animasyon korundu."))
            elif result.multiple_frames:
                print("    " + tr("Çok kareli dosyanın ana/ilk görseli dönüştürüldü."))
        except ConversionError as error:
            failures += 1
            print(tr("HATA  {name}: {error}", name=source.name, error=error), file=sys.stderr)
    print(trn("{succeeded} başarılı, {failed} hatalı, {count} desteklenmeyen öğe.",
              ignored, succeeded=len(files) - failures, failed=failures))
    return 1 if failures else 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        raise SystemExit(130)
