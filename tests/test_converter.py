from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
from random import Random
from struct import pack

import pytest
from PIL import Image, ImageCms, TiffImagePlugin

from formatlas.converter import ConversionError, ConversionOptions, ResizeOptions, calculate_resize, collect_files, convert_image
from formatlas.photo_adjustments import PhotoAdjustments


@pytest.fixture
def heic_file(tmp_path):
    path = tmp_path / "İstanbul fotoğrafı.HEIC"
    with Image.new("RGB", (96, 64), (30, 100, 180)) as image:
        exif = Image.Exif()
        exif[271] = "Formatlas test camera"
        image.save(path, format="HEIF", quality=90, exif=exif)
    return path


@pytest.mark.parametrize("format_name,extension,pillow_format", [("JPG", ".jpg", "JPEG"), ("JPEG", ".jpeg", "JPEG"), ("PNG", ".png", "PNG"), ("WEBP", ".webp", "WEBP")])
def test_real_heic_conversion(heic_file, format_name, extension, pillow_format):
    original = heic_file.read_bytes()
    result = convert_image(heic_file, ConversionOptions(format_name))
    assert result.destination.suffix == extension
    assert result.destination.parent == heic_file.parent / "Formatlas"
    assert result.source_bytes == len(original)
    assert result.output_bytes > 0
    assert heic_file.read_bytes() == original
    with Image.open(result.destination) as output:
        assert output.format == pillow_format
        assert output.size == (96, 64)
        assert output.getexif().get(271) is None
        assert abs(output.convert("RGB").getpixel((20, 20))[2] - 180) < 12


def test_preserves_opt_in_exif(heic_file):
    result = convert_image(heic_file, ConversionOptions("PNG", keep_metadata=True))
    with Image.open(result.destination) as output:
        assert output.getexif()[271] == "Formatlas test camera"


def test_camera_raw_renders_the_sensor_with_orientation_and_optional_metadata(tmp_path):
    path = tmp_path / "Kamera çekimi.DNG"
    width, height = 192, 128
    tags = TiffImagePlugin.ImageFileDirectory_v2()
    rational = TiffImagePlugin.IFDRational
    fields = {
        262: (3, 32803),  # Bayer CFA photometric interpretation
        271: (2, "Formatlas"),
        272: (2, "Test Camera"),
        274: (3, 6),
        33421: (3, (2, 2)),
        33422: (1, b"\x00\x01\x01\x02"),
        34665: (4, {33434: rational(1, 125), 36867: "2026:11:29 10:15:30"}),
        50706: (1, b"\x01\x04\x00\x00"),
        50707: (1, b"\x01\x01\x00\x00"),
        50708: (2, "Formatlas Synthetic RAW"),
        50713: (3, (1, 1)),
        50714: (5, rational(0)),
        50717: (4, 8000),
        50721: (10, tuple(rational(int(index % 4 == 0)) for index in range(9))),
        50728: (5, (rational(1),) * 3),
        50778: (3, 21),
    }
    for tag, (kind, value) in fields.items():
        tags.tagtype[tag] = kind
        tags[tag] = value
    sensor = [300 + x * 15 + y * 22 + (x + y) % 2 * 800 for y in range(height) for x in range(width)]
    with Image.frombytes("I;16", (width, height), pack(f"<{len(sensor)}H", *sensor)) as image:
        image.save(path, format="TIFF", tiffinfo=tags)
    original = path.read_bytes()

    kept = convert_image(path, ConversionOptions("PNG", keep_metadata=True))
    stripped = convert_image(path, ConversionOptions("TIFF"))
    with Image.open(kept.destination) as result, Image.open(stripped.destination) as no_metadata:
        assert result.size == no_metadata.size == (height, width)
        assert result.mode == "RGB" and result.info["icc_profile"]
        assert result.tobytes() == no_metadata.tobytes()
        assert len(set(result.get_flattened_data())) > 100
        exif = result.getexif()
        assert exif[271] == "Formatlas" and 274 not in exif
        assert exif.get_ifd(34665)[36867] == "2026:11:29 10:15:30"
        assert no_metadata.getexif().get(271) is None
    assert path.read_bytes() == original


def test_camera_raw_reads_embedded_metadata_before_rendering(tmp_path, monkeypatch):
    from contextlib import nullcontext
    from io import BytesIO
    from types import SimpleNamespace

    import numpy as np
    import rawpy

    source = tmp_path / "Önizlemeli.CR3"
    source.write_bytes(b"CR3 test")
    exif = Image.Exif()
    exif[272] = "Kamera"
    preview = BytesIO()
    with Image.new("RGB", (8, 6)) as thumb:
        thumb.save(preview, format="JPEG", exif=exif)
    calls = []

    def extract_thumb():
        calls.append("preview")
        return SimpleNamespace(format=rawpy.ThumbFormat.JPEG, data=preview.getvalue())

    def postprocess(**_):
        calls.append("pixels")
        return np.zeros((6, 8, 3), dtype=np.uint8)

    decoder = SimpleNamespace(
        sizes=SimpleNamespace(iwidth=8, iheight=6), extract_thumb=extract_thumb, postprocess=postprocess,
    )
    monkeypatch.setattr(rawpy, "imread", lambda stream: nullcontext(decoder))
    converted = convert_image(source, ConversionOptions("PNG", keep_metadata=True))
    with Image.open(converted.destination) as result:
        assert result.size == (8, 6)
        assert result.getexif()[272] == "Kamera"
    assert calls == ["preview", "pixels"]


def test_animation_adjustments_use_the_same_tone_curve_in_every_frame(tmp_path):
    source = tmp_path / "tonlar.png"
    with Image.new("RGBA", (32, 24), (60, 60, 60, 255)) as first, Image.new("RGBA", (32, 24), (95, 95, 95, 255)) as second:
        first.paste((140, 140, 140, 255), (16, 0, 32, 24))
        second.paste((185, 185, 185, 255), (16, 0, 32, 24))
        for frame in (first, second):
            frame.paste((95, 95, 95, 255), (2, 2, 12, 10))
            frame.paste((255, 0, 255, 0), (20, 2, 29, 8))
        first.save(source, save_all=True, append_images=[second], duration=[130, 230], loop=0)
    result = convert_image(source, ConversionOptions("GIF", adjustments=PhotoAdjustments(auto_tone=True)))
    assert result.animation_preserved
    with Image.open(result.destination) as animation:
        assert animation.n_frames == 2
        brightness = []
        for index, duration in enumerate((130, 230)):
            animation.seek(index)
            assert animation.info["duration"] == duration
            with animation.convert("RGBA") as frame:
                brightness.append(frame.getpixel((4, 4)))
                assert frame.getpixel((24, 4))[3] == 0
        assert brightness[0] == brightness[1]
        assert brightness[0][0] > 95


def test_image_queue_paths_follow_a_moved_folder(tmp_path):
    from formatlas.queue_plan import load_image_plan, save_image_plan

    root = tmp_path / "Fotoğraflar"
    root.mkdir()
    source = root / "Kamera.png"
    source.touch()
    external = tmp_path / "Ayrı.png"
    external.touch()
    plan = root / "Proje.fmtqueue"
    save_image_plan(plan, [source, external], ConversionOptions("PNG", root / "Çıktı"))
    moved = root.rename(tmp_path / "Arşiv")
    paths, options = load_image_plan(moved / plan.name)
    assert paths == [moved / source.name, external]
    assert options.output_dir == moved / "Çıktı"


@pytest.mark.parametrize("fmt", ["JPG", "WEBP", "AVIF"])
def test_photo_size_limit_preserves_dimensions_and_requested_metadata(tmp_path, fmt):
    source = tmp_path / "Ayrıntılı.png"
    size = (320, 240)
    exif = Image.Exif()
    exif[315] = "Formatlas"
    with Image.frombytes("RGB", size, Random(92).randbytes(size[0] * size[1] * 3)) as photo:
        photo.save(source, exif=exif)
    original = source.read_bytes()
    result = convert_image(source, ConversionOptions(fmt, quality=95, keep_metadata=True, max_output_bytes=31_000))
    assert result.output_bytes == result.destination.stat().st_size <= 31_000
    assert 0 < result.applied_quality < 95
    with Image.open(result.destination) as output:
        assert output.size == size and output.getexif()[315] == "Formatlas"
    assert source.read_bytes() == original


def test_photo_size_limit_failure_leaves_no_partial_file(tmp_path):
    source = tmp_path / "foto.png"
    with Image.new("RGB", (20, 20), "blue") as photo:
        photo.save(source)
    directory = tmp_path / "output"
    with pytest.raises(ConversionError, match="sığmıyor"):
        convert_image(source, ConversionOptions("JPG", directory, max_output_bytes=100))
    assert not list(directory.iterdir())


def test_exif_orientation_is_applied_once(tmp_path):
    source = tmp_path / "portrait.jpg"
    with Image.new("RGB", (60, 40), "red") as image:
        exif = Image.Exif()
        exif[274] = 6
        exif[271] = "Test"
        image.save(source, exif=exif)
    result = convert_image(source, ConversionOptions("PNG", keep_metadata=True))
    with Image.open(result.destination) as output:
        assert output.size == (40, 60)
        assert output.getexif().get(274, 1) == 1
        assert output.getexif()[271] == "Test"


@pytest.mark.parametrize("fmt", ["PNG", "WEBP"])
def test_transparency_retained(tmp_path, fmt):
    source = tmp_path / "alpha.png"
    with Image.new("RGBA", (16, 16), (200, 0, 0, 0)) as image:
        image.save(source)
    result = convert_image(source, ConversionOptions(fmt))
    with Image.open(result.destination) as output:
        assert output.convert("RGBA").getpixel((0, 0))[3] == 0


def test_jpeg_transparency_is_white(tmp_path):
    source = tmp_path / "alpha.png"
    with Image.new("RGBA", (16, 16), (255, 0, 0, 0)) as image:
        image.save(source)
    result = convert_image(source, ConversionOptions("JPG"))
    with Image.open(result.destination) as output:
        assert output.getpixel((0, 0)) == (255, 255, 255)


def test_collision_and_source_are_never_overwritten(tmp_path):
    source = tmp_path / "photo.jpg"
    with Image.new("RGB", (16, 16), "blue") as image:
        image.save(source)
    before = source.read_bytes()
    first = convert_image(source, ConversionOptions("JPG", tmp_path))
    second = convert_image(source, ConversionOptions("JPG", tmp_path))
    assert first.destination.name == "photo (1).jpg"
    assert second.destination.name == "photo (2).jpg"
    assert source.read_bytes() == before


def test_parallel_conversions_have_unique_names(heic_file, tmp_path):
    with ThreadPoolExecutor(max_workers=4) as executor:
        results = list(executor.map(lambda _: convert_image(heic_file, ConversionOptions("PNG", tmp_path / "out")), range(4)))
    assert len({result.destination for result in results}) == 4
    assert all(result.destination.is_file() for result in results)


def test_corrupt_image_leaves_no_partial_output(tmp_path):
    source = tmp_path / "broken.heic"
    source.write_bytes(b"not an image")
    output_dir = tmp_path / "out"
    with pytest.raises(ConversionError, match="okunamadı"):
        convert_image(source, ConversionOptions("JPG", output_dir))
    assert not output_dir.exists() or not list(output_dir.iterdir())


def test_failed_encoding_removes_temporary_file(heic_file, tmp_path, monkeypatch):
    def fail(*args, **kwargs):
        raise OSError("Disk full")
    monkeypatch.setattr(Image.Image, "save", fail)
    output_dir = tmp_path / "out"
    with pytest.raises(ConversionError, match="Disk full"):
        convert_image(heic_file, ConversionOptions("JPG", output_dir))
    assert list(output_dir.iterdir()) == []


def test_color_profile_survives_metadata_removal(tmp_path):
    source = tmp_path / "profile.png"
    profile = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    with Image.new("RGB", (16, 16), "red") as image:
        image.save(source, icc_profile=profile)
    result = convert_image(source, ConversionOptions("JPG"))
    with Image.open(result.destination) as output:
        assert output.info["icc_profile"] == profile


def test_multiple_frames_are_reported(tmp_path):
    source = tmp_path / "frames.heic"
    with Image.new("RGB", (64, 64), "red") as first, Image.new("RGB", (64, 64), "blue") as second:
        first.save(source, format="HEIF", save_all=True, append_images=[second])
    result = convert_image(source, ConversionOptions("PNG"))
    assert result.multiple_frames
    with Image.open(result.destination) as output:
        red, green, blue = output.getpixel((30, 30))
        assert red > blue


def test_collect_files_deduplicates_and_does_not_recurse(heic_file, tmp_path):
    (tmp_path / "notes.txt").write_text("hello", encoding="utf-8")
    subdir = tmp_path / "subdir"
    subdir.mkdir()
    with Image.new("RGB", (16, 16)) as image:
        image.save(subdir / "hidden.png")
    files, ignored = collect_files([tmp_path, heic_file])
    assert files == [heic_file.resolve()]
    assert ignored == 2


@pytest.mark.parametrize("kwargs", [
    {"quality": 0}, {"quality": 101}, {"output_format": "unknown"}, {"rotation": 45}, {"mirror": "up"},
])
def test_invalid_options_rejected(kwargs):
    with pytest.raises(ValueError):
        ConversionOptions(**kwargs)


def test_missing_file_is_clear(tmp_path):
    with pytest.raises(ConversionError, match="bulunamadı"):
        convert_image(tmp_path / "missing.heic", ConversionOptions())


@pytest.mark.parametrize("size,resize,expected", [
    ((400, 200), ResizeOptions(), (400, 200)),
    ((400, 200), ResizeOptions("pixels", width=100), (100, 50)),
    ((400, 200), ResizeOptions("pixels", height=50), (100, 50)),
    ((400, 200), ResizeOptions("pixels", width=100, height=100), (100, 50)),
    ((200, 400), ResizeOptions("pixels", width=100, height=100), (50, 100)),
    ((40, 20), ResizeOptions("pixels", width=100), (40, 20)),
    ((40, 20), ResizeOptions("pixels", width=100, prevent_upscale=False), (100, 50)),
    ((400, 200), ResizeOptions("pixels", width=100, height=100, keep_aspect_ratio=False), (100, 100)),
    ((40, 200), ResizeOptions("pixels", width=100, height=100, keep_aspect_ratio=False), (40, 100)),
    ((400, 200), ResizeOptions("percent", percent=50), (200, 100)),
    ((400, 200), ResizeOptions("percent", percent=200), (400, 200)),
    ((400, 200), ResizeOptions("percent", percent=200, prevent_upscale=False), (800, 400)),
    ((1, 3), ResizeOptions("percent", percent=1), (1, 1)),
])
def test_resize_dimensions(size, resize, expected):
    assert calculate_resize(size, resize) == expected


@pytest.mark.parametrize("kwargs", [
    {"mode": "unknown"}, {"mode": "pixels"},
    {"mode": "pixels", "width": 100, "keep_aspect_ratio": False},
    {"width": 0}, {"height": -1}, {"width": 30_001},
    {"mode": "percent", "percent": 0}, {"mode": "percent", "percent": 1001},
])
def test_invalid_resize_options_rejected(kwargs):
    with pytest.raises(ValueError):
        ResizeOptions(**kwargs)


def test_oversized_resize_is_rejected():
    with pytest.raises(ValueError, match="80 milyon"):
        calculate_resize((1000, 1000), ResizeOptions("pixels", width=30_000, height=30_000, prevent_upscale=False))


@pytest.mark.parametrize("fmt", ["JPG", "JPEG", "PNG", "WEBP"])
def test_real_heic_resizes_in_every_output_format(heic_file, fmt):
    original = heic_file.read_bytes()
    result = convert_image(heic_file, ConversionOptions(fmt, resize=ResizeOptions("percent", percent=50)))
    assert (result.width, result.height) == (48, 32)
    with Image.open(result.destination) as output:
        assert output.size == (48, 32)
    assert heic_file.read_bytes() == original


def test_resize_uses_oriented_dimensions_and_updates_exif(tmp_path):
    source = tmp_path / "portrait.jpg"
    with Image.new("RGB", (120, 80), "red") as image:
        exif = Image.Exif()
        exif[274] = 6
        exif[271] = "Camera"
        exif[256], exif[257] = (120, 80)
        exif[34665] = {40962: 120, 40963: 80, 36867: "2026:11:09 10:00:00"}
        image.save(source, exif=exif)
    result = convert_image(source, ConversionOptions("PNG", keep_metadata=True, resize=ResizeOptions("pixels", width=40)))
    with Image.open(result.destination) as output:
        assert output.size == (40, 60)
        exif = output.getexif()
        assert exif.get(274, 1) == 1
        assert (exif[256], exif[257]) == output.size
        assert (exif.get_ifd(34665)[40962], exif.get_ifd(34665)[40963]) == output.size
        assert exif[271] == "Camera"
        assert exif.get_ifd(34665)[36867] == "2026:11:09 10:00:00"


def test_resizing_preserves_alpha_and_color_profile(tmp_path):
    source = tmp_path / "alpha.png"
    profile = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    with Image.new("RGBA", (80, 40), (200, 100, 0, 128)) as image:
        image.save(source, icc_profile=profile)
    result = convert_image(source, ConversionOptions("PNG", resize=ResizeOptions("pixels", width=40)))
    with Image.open(result.destination) as output:
        assert output.size == (40, 20)
        assert output.getpixel((10, 10))[3] == 128
        assert output.info["icc_profile"] == profile


def test_avif_round_trip_preserves_transparency(tmp_path):
    source = tmp_path / "saydam.png"
    with Image.new("RGBA", (56, 32), (35, 110, 180, 90)) as image:
        image.save(source)
    avif = convert_image(source, ConversionOptions("AVIF", quality=95)).destination
    assert avif.suffix == ".avif"
    with Image.open(avif) as encoded:
        assert encoded.format == "AVIF"
    result = convert_image(avif, ConversionOptions("PNG", tmp_path / "round-trip"))
    with Image.open(result.destination) as decoded:
        assert decoded.size == (56, 32)
        pixel = decoded.getpixel((20, 12))
        assert pixel[3] == 90
        assert all(abs(actual - expected) <= 4 for actual, expected in zip(pixel[:3], (35, 110, 180)))


def test_bmp_flattens_keyed_transparency_on_white(tmp_path):
    source = tmp_path / "keyed.png"
    with Image.new("RGB", (8, 8), "red") as image:
        image.putpixel((0, 0), (0, 255, 0))
        image.save(source, transparency=(255, 0, 0))
    result = convert_image(source, ConversionOptions("BMP"))
    assert result.destination.suffix == ".bmp"
    with Image.open(result.destination) as output:
        assert output.format == "BMP"
        assert output.getpixel((0, 0)) == (0, 255, 0)
        assert output.getpixel((1, 0)) == (255, 255, 255)


def test_tiff_keeps_16_bit_samples_and_opt_in_metadata(tmp_path):
    source = tmp_path / "scan.png"
    with Image.new("I;16", (3, 1)) as image:
        image.putdata([1024, 32768, 65530])
        exif = Image.Exif()
        exif[271] = "Camera"
        exif[34665] = {36867: "2026:11:27 12:30:00"}
        image.save(source, exif=exif)

    for keep in (False, True):
        result = convert_image(source, ConversionOptions("TIFF", keep_metadata=keep))
        assert result.destination.suffix == ".tiff"
        with Image.open(result.destination) as output:
            assert output.format == "TIFF"
            assert output.mode == "I;16"
            assert output.get_flattened_data() == (1024, 32768, 65530)
            assert output.getexif().get(271) == ("Camera" if keep else None)
            assert output.getexif().get_ifd(34665).get(36867) == ("2026:11:27 12:30:00" if keep else None)


def test_png_keeps_16_bit_grayscale_samples_and_transparency_key(tmp_path):
    source = tmp_path / "scan.png"
    with Image.new("I;16", (3, 1)) as image:
        image.putdata([1028, 32896, 65535])
        image.save(source, transparency=65535)

    result = convert_image(source, ConversionOptions("PNG"))

    with Image.open(result.destination) as image:
        assert image.mode == "I;16"
        assert image.get_flattened_data() == (1028, 32896, 65535)
        assert image.info["transparency"] == 65535


@pytest.mark.parametrize("format", ("GIF", "TGA"))
def test_8_bit_output_scales_scan_tones_and_keeps_transparency(tmp_path, format):
    source = tmp_path / "scan.png"
    with Image.new("I;16", (3, 1)) as image:
        image.putdata([1028, 32896, 65535])
        image.save(source, transparency=65535)

    result = convert_image(source, ConversionOptions(format))

    with Image.open(result.destination) as encoded, encoded.convert("RGBA") as image:
        assert image.getpixel((0, 0)) == (4, 4, 4, 255)
        assert image.getpixel((1, 0)) == (128, 128, 128, 255)
        assert image.getpixel((2, 0))[3] == 0


def test_photo_adjustments_keep_scan_tones_and_transparency(tmp_path):
    source = tmp_path / "scan.png"
    with Image.new("I;16", (3, 1)) as image:
        image.putdata([1028, 32896, 65535])
        image.save(source, transparency=65535)

    result = convert_image(source, ConversionOptions("PNG", adjustments=PhotoAdjustments(brightness=0.5)))

    with Image.open(result.destination) as image:
        assert image.getpixel((0, 0)) == (2, 2, 2, 255)
        assert image.getpixel((1, 0)) == (64, 64, 64, 255)
        assert image.getpixel((2, 0))[3] == 0


def test_photo_preview_keeps_scan_tones_and_transparency(tmp_path):
    from formatlas.photo_window import PhotoPreviewThread

    source = tmp_path / "scan.png"
    with Image.new("I;16", (2, 1)) as image:
        image.putdata([32896, 65535])
        image.save(source, transparency=65535)
    images = []
    worker = PhotoPreviewThread(source, 1, None)
    worker.ready.connect(lambda image, profile: images.append(image))

    worker.run()

    assert len(images) == 1
    with images[0] as image:
        assert image.getpixel((0, 0)) == (128, 128, 128, 255)
        assert image.getpixel((1, 0))[3] == 0


def test_palette_to_jpeg_retains_rgb_profile(tmp_path):
    source = tmp_path / "palette.png"
    profile = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    with Image.new("P", (3, 2)) as image:
        image.putpalette([35, 70, 18])
        image.save(source, icc_profile=profile)

    result = convert_image(source, ConversionOptions("JPG"))

    with Image.open(result.destination) as image:
        assert image.info["icc_profile"] == profile


def test_gif_colors_are_converted_without_filling_keyed_transparency(tmp_path):
    source = tmp_path / "keyed.png"
    profile = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    with Image.new("RGB", (2, 1), "blue") as image:
        image.putpixel((0, 0), (255, 0, 0))
        image.save(source, icc_profile=profile, transparency=(255, 0, 0))

    result = convert_image(source, ConversionOptions("GIF"))

    with Image.open(result.destination) as encoded, encoded.convert("RGBA") as image:
        assert image.getpixel((0, 0))[3] == 0
        assert image.getpixel((1, 0)) == (0, 0, 255, 255)


@pytest.mark.parametrize("destination", ("GIF", "preview"))
def test_profiled_cmyk_photos_stay_opaque(tmp_path, destination):
    from formatlas.photo_window import PhotoPreviewThread

    cmyk_profile = Path(os.environ.get("SystemRoot", "C:/Windows")) / "System32/spool/drivers/color/RSWOP.icm"
    if not cmyk_profile.is_file():
        pytest.skip("Windows CMYK profile is unavailable")
    source = tmp_path / "print.jpg"
    with Image.new("CMYK", (8, 8), (0, 255, 255, 0)) as image:
        image.save(source, icc_profile=cmyk_profile.read_bytes())

    if destination == "GIF":
        result = convert_image(source, ConversionOptions("GIF"))
        with Image.open(result.destination) as encoded:
            rgba = encoded.convert("RGBA")
    else:
        images = []
        worker = PhotoPreviewThread(source, 1, None)
        worker.ready.connect(lambda image, profile: images.append(image))
        worker.run()
        assert len(images) == 1
        rgba = images[0]

    with rgba:
        red, green, blue, alpha = rgba.getpixel((0, 0))
        assert alpha == 255
        assert red > 180 and green < 100 and blue < 100


def test_ico_has_seven_transparent_square_sizes(tmp_path):
    source = tmp_path / "wide.png"
    with Image.new("RGBA", (128, 64), (30, 150, 40, 255)) as image:
        image.save(source)
    result = convert_image(source, ConversionOptions("ICO"))
    assert (result.width, result.height) == (256, 256)
    with Image.open(result.destination) as icon:
        assert icon.format == "ICO"
        assert icon.ico.sizes() == {(edge, edge) for edge in (16, 24, 32, 48, 64, 128, 256)}
        with icon.ico.getimage((32, 32)) as frame:
            assert frame.getpixel((0, 0))[3] == 0
            assert frame.getpixel((0, 8)) == (30, 150, 40, 255)
            assert frame.getpixel((31, 23)) == (30, 150, 40, 255)
            assert frame.getpixel((16, 24))[3] == 0


def test_animated_gif_preserves_timing_and_clears_the_previous_frame(tmp_path):
    source = tmp_path / "animasyon.png"
    with Image.new("RGBA", (16, 12)) as red, Image.new("RGBA", (16, 12)) as blue:
        red.paste((255, 0, 0, 255), (0, 0, 5, 5))
        blue.paste((0, 0, 255, 255), (10, 8, 16, 12))
        red.save(source, save_all=True, append_images=[blue], duration=[120, 230], loop=0)
    output = convert_image(source, ConversionOptions("GIF", rotation=90))
    assert output.animation_preserved and output.multiple_frames
    with Image.open(output.destination) as encoded:
        assert encoded.n_frames == 2 and encoded.info["loop"] == 0
        assert encoded.size == (12, 16)
        assert encoded.info["duration"] == 120
        with encoded.convert("RGBA") as first:
            assert first.getpixel((11, 0)) == (255, 0, 0, 255)
        encoded.seek(1)
        assert encoded.info["duration"] == 230
        with encoded.convert("RGBA") as second:
            assert second.getpixel((11, 0))[3] == 0
            assert second.getpixel((0, 15)) == (0, 0, 255, 255)


def test_tga_round_trip_preserves_alpha_and_manual_transform(tmp_path):
    source = tmp_path / "saydam.png"
    with Image.new("RGBA", (3, 2)) as image:
        image.putpixel((0, 0), (13, 43, 123, 70))
        image.save(source)
    output = convert_image(source, ConversionOptions("TGA", rotation=90, mirror="horizontal"))
    returned = convert_image(output.destination, ConversionOptions("PNG"))
    with Image.open(returned.destination) as image:
        assert image.size == (2, 3)
        assert image.getpixel((0, 0)) == (13, 43, 123, 70)

