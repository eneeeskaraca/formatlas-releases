import struct
import zlib

import pytest
from PIL import Image, ImageCms, ImageDraw, ImageOps, PngImagePlugin


def photo_exif():
    exif = Image.Exif()
    exif[274] = 6
    exif[271] = "Camera make"
    exif[306] = "2026:12:08 12:30:00"
    exif[34853] = {1: "N", 2: (41.0, 1.0, 2.0)}
    return exif


def replace_png_chunk(path, kind, replace):
    original = path.read_bytes()
    offset = 8
    while offset < len(original):
        length, name = struct.unpack_from(">I4s", original, offset)
        end = offset + 12 + length
        if name == kind:
            data = replace(original[offset + 8:end - 4])
            chunk = struct.pack(">I4s", len(data), kind) + data + struct.pack(">I", zlib.crc32(kind + data))
            path.write_bytes(original[:offset] + chunk + original[end:])
            return
        offset = end
    raise AssertionError(f"No {kind!r} chunk")


def test_metadata_jpeg_preserves_progressive_pixels_profile_and_orientation(tmp_path):
    from formatlas.metadata_tools import clean_metadata

    path = tmp_path / "Fotoğraf.JPG"
    profile = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    with Image.new("RGB", (50, 32), "red") as image:
        ImageDraw.Draw(image).rectangle((4, 8, 15, 20), fill="blue")
        image.save(path, progressive=True, icc_profile=profile, exif=photo_exif(),
                   xmp=b"private xmp", comment=b"private comment")
    initial = path.read_bytes()
    late_comment = b"private comment after the last scan"
    initial = initial[:-2] + b"\xff\xfe" + struct.pack(">H", 2 + len(late_comment)) + late_comment + initial[-2:] + b"private tail"
    path.write_bytes(initial)

    result = clean_metadata(path)
    assert result.destination == tmp_path / "Formatlas" / "Fotoğraf-temiz.JPG"
    assert {"EXIF", "XMP", "Yorum", "Dosya sonu verisi"} <= set(result.removed)
    assert path.read_bytes() == initial
    assert b"private" not in result.destination.read_bytes()
    with Image.open(path) as original, Image.open(result.destination) as cleaned:
        assert original.tobytes() == cleaned.tobytes()
        assert cleaned.info["icc_profile"] == profile
        assert cleaned.info["progressive"]
        assert dict(cleaned.getexif()) == {274: 6}
        assert ImageOps.exif_transpose(original).tobytes() == ImageOps.exif_transpose(cleaned).tobytes()


def test_metadata_png_keeps_animation_alpha_and_color_profile(tmp_path):
    from formatlas.metadata_tools import clean_metadata

    path = tmp_path / "animasyon.png"
    info = PngImagePlugin.PngInfo()
    info.add_text("Author", "Private author")
    info.add_itxt("XML:com.adobe.xmp", "private xmp")
    profile = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    with Image.new("RGBA", (30, 40), (255, 0, 0, 230)) as first, Image.new("RGBA", (30, 40), (0, 0, 255, 160)) as second:
        first.save(path, save_all=True, append_images=[second], loop=3, duration=[200, 300],
                   pnginfo=info, exif=photo_exif(), icc_profile=profile)
    replace_png_chunk(path, b"iCCP", lambda data: b"Private profile name\0" + data.split(b"\0", 1)[1] + b"private ICC tail")
    initial = path.read_bytes()
    result = clean_metadata(path, tmp_path)
    assert result.destination.name == "animasyon-temiz.png"
    assert {"EXIF", "PNG metin alanları"} <= set(result.removed)
    assert path.read_bytes() == initial
    assert b"private xmp" not in result.destination.read_bytes()
    assert b"Private profile name" not in result.destination.read_bytes()
    assert b"private ICC tail" not in result.destination.read_bytes()
    with Image.open(path) as original, Image.open(result.destination) as cleaned:
        assert cleaned.n_frames == 2 and cleaned.info["loop"] == 3
        assert cleaned.info["icc_profile"] == profile
        assert dict(cleaned.getexif()) == {274: 6}
        assert "Author" not in cleaned.info
        for index in range(2):
            original.seek(index)
            cleaned.seek(index)
            assert original.tobytes() == cleaned.tobytes()
            assert original.info["duration"] == cleaned.info["duration"]


def test_metadata_jpeg_keeps_icc_bytes_and_removes_padding_after_the_profile(tmp_path):
    from formatlas.metadata_tools import clean_metadata

    path = tmp_path / "renk.jpeg"
    profile = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    with Image.new("RGB", (64, 32), "red") as image:
        image.save(path, icc_profile=profile + b"private profile tail")
    result = clean_metadata(path)
    with Image.open(result.destination) as cleaned:
        assert cleaned.info["icc_profile"] == profile
    assert b"private profile tail" not in result.destination.read_bytes()


def test_metadata_jpeg_preserves_xmp_only_orientation_with_a_custom_prefix(tmp_path):
    from formatlas.metadata_tools import clean_metadata

    path = tmp_path / "yön.jpg"
    xmp = b'<x xmlns:camera="http://ns.adobe.com/tiff/1.0/" camera:Orientation = "6" note="private"/>'
    with Image.new("RGB", (30, 40), "red") as image:
        image.save(path, xmp=xmp)
    result = clean_metadata(path)
    with Image.open(result.destination) as cleaned:
        assert dict(cleaned.getexif()) == {274: 6}
        assert "xmp" not in cleaned.info
    assert b"private" not in result.destination.read_bytes()


def test_metadata_exif_selection_leaves_xmp_only_orientation_in_its_original_packet(tmp_path):
    from formatlas.metadata_tools import clean_metadata

    path = tmp_path / "xmp-yön.jpg"
    packet = b'<x xmlns:tiff="http://ns.adobe.com/tiff/1.0/" tiff:Orientation="6"/>'
    with Image.new("RGB", (30, 40), "red") as image:
        image.save(path, xmp=packet)
    result = clean_metadata(path, remove={"exif"})
    assert result.removed == ()
    with Image.open(result.destination) as cleaned:
        assert cleaned.info["xmp"] == packet
        assert "exif" not in cleaned.info


def test_metadata_keeps_render_bearing_jpeg_extensions_out_of_the_clean_copies(tmp_path):
    from formatlas.metadata_tools import MetadataError, clean_metadata

    path = tmp_path / "katmanli.jpg"
    with Image.new("RGB", (30, 40), "red") as image:
        image.save(path)
    source = path.read_bytes()
    box = b"JP" + struct.pack(">HII4s", 1, 1, 9, b"RESI") + b"\0"
    path.write_bytes(source[:2] + b"\xff\xeb" + struct.pack(">H", len(box) + 2) + box + source[2:])
    with pytest.raises(MetadataError, match="JPEG XT"):
        clean_metadata(path)
    root = tmp_path / "Formatlas"
    assert not root.exists() or list(root.iterdir()) == []


@pytest.mark.parametrize("kind", [b"IEND", b"fdAT"])
def test_metadata_rejects_invalid_png_controls_or_later_animation_frames(tmp_path, kind):
    from formatlas.metadata_tools import MetadataError, clean_metadata

    path = tmp_path / "animasyon.png"
    with Image.new("RGBA", (30, 40), "red") as first, Image.new("RGBA", (30, 40), "blue") as second:
        first.save(path, save_all=True, append_images=[second], duration=200)
    replace_png_chunk(path, kind, lambda data: data[:4] + b"private data")
    with pytest.raises(MetadataError):
        clean_metadata(path)
    root = tmp_path / "Formatlas"
    assert not root.exists() or list(root.iterdir()) == []


@pytest.mark.parametrize("extension", ["jpg", "png"])
def test_metadata_truncation_never_creates_a_copy(tmp_path, extension):
    from formatlas.metadata_tools import MetadataError, clean_metadata

    source = tmp_path / f"bozuk.{extension}"
    with Image.new("RGB", (30, 40), "red") as image:
        image.save(source)
    source.write_bytes(source.read_bytes()[:-10])
    destination = tmp_path / "çıktı"
    with pytest.raises(MetadataError):
        clean_metadata(source, destination)
    assert not destination.exists() or list(destination.iterdir()) == []


def test_metadata_preserves_existing_output_and_handles_a_clean_file(tmp_path):
    from formatlas.metadata_tools import clean_metadata

    source = tmp_path / "yeni.png"
    with Image.new("RGB", (30, 40), "green") as image:
        image.save(source)
    existing = tmp_path / "yeni-temiz.png"
    existing.write_bytes(b"earlier copy")
    result = clean_metadata(source, tmp_path)
    assert existing.read_bytes() == b"earlier copy"
    assert result.destination.name == "yeni-temiz (1).png"
    assert result.removed == ()
    assert source.read_bytes() == result.destination.read_bytes()


def test_metadata_can_remove_only_xmp_from_a_jpeg(tmp_path):
    from formatlas.metadata_tools import clean_metadata

    source = tmp_path / "seçim.jpg"
    profile = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    with Image.new("RGB", (32, 24), "red") as image:
        image.save(source, exif=photo_exif(), icc_profile=profile, xmp=b"private xmp", comment=b"keep comment")
    result = clean_metadata(source, remove={"xmp"})
    assert result.removed == ("XMP",)
    with Image.open(result.destination) as cleaned, Image.open(source) as original:
        assert "xmp" not in cleaned.info
        assert cleaned.info["comment"] == b"keep comment"
        assert cleaned.info["icc_profile"] == profile
        assert cleaned.info["exif"] == original.info["exif"]


def test_metadata_can_remove_png_text_separately_from_xmp(tmp_path):
    from formatlas.metadata_tools import clean_metadata

    source = tmp_path / "seçim.png"
    info = PngImagePlugin.PngInfo()
    info.add_text("Title", "private title", zip=True)
    info.add_itxt("XML:com.adobe.xmp", "<packet>keep xmp</packet>", zip=True)
    with Image.new("RGBA", (32, 24), "red") as image:
        image.save(source, pnginfo=info, exif=photo_exif())
    result = clean_metadata(source, remove={"text"})
    assert result.removed == ("PNG metin alanları",)
    with Image.open(result.destination) as cleaned, Image.open(source) as original:
        assert "Title" not in cleaned.info
        assert cleaned.info["XML:com.adobe.xmp"] == "<packet>keep xmp</packet>"
        assert cleaned.info["exif"] == original.info["exif"]


@pytest.mark.parametrize("extension", ["jpg", "png"])
def test_metadata_can_remove_exif_orientation_without_dropping_other_exif(tmp_path, extension):
    from formatlas.metadata_tools import clean_metadata

    source = tmp_path / f"yön.{extension}"
    with Image.new("RGB", (30, 20), "blue") as image:
        image.save(source, exif=photo_exif())
    result = clean_metadata(source, remove={"orientation"})
    assert result.removed == ("EXIF yön bilgisi",)
    with Image.open(result.destination) as cleaned, Image.open(source) as original:
        assert 274 not in cleaned.getexif()
        assert cleaned.getexif()[271] == original.getexif()[271]
        assert cleaned.getexif().get_ifd(34853) == original.getexif().get_ifd(34853)
        assert cleaned.tobytes() == original.tobytes()


def test_metadata_removes_xmp_only_orientation_by_retaining_it_in_exif(tmp_path):
    from formatlas.metadata_tools import clean_metadata

    source = tmp_path / "yön.jpg"
    exif = photo_exif()
    del exif[274]
    xmp = b'<x xmlns:camera="http://ns.adobe.com/tiff/1.0/" camera:Orientation="6"/>'
    with Image.new("RGB", (32, 24), "red") as image:
        image.save(source, exif=exif, xmp=xmp)
    result = clean_metadata(source, remove={"xmp"})
    with Image.open(result.destination) as cleaned:
        assert cleaned.getexif()[274] == 6
        assert cleaned.getexif()[271] == "Camera make"
        assert cleaned.getexif().get_ifd(34853)
        assert "xmp" not in cleaned.info


def test_metadata_reads_png_xmp_after_image_data_when_preserving_orientation(tmp_path):
    from formatlas.metadata_tools import clean_metadata

    source = tmp_path / "yön.png"
    exif = photo_exif()
    del exif[274]
    xmp = b'<x xmlns:tiff="http://ns.adobe.com/tiff/1.0/" tiff:Orientation="6"/>'
    with Image.new("RGB", (32, 24), "red") as image:
        image.save(source, exif=exif)
    original = source.read_bytes()
    payload = b"XML:com.adobe.xmp\0\0\0\0\0" + xmp
    text_chunk = struct.pack(">I4s", len(payload), b"iTXt") + payload + struct.pack(">I", zlib.crc32(b"iTXt" + payload))
    source.write_bytes(original[:-12] + text_chunk + original[-12:])
    result = clean_metadata(source, remove={"xmp"})
    with Image.open(result.destination) as cleaned:
        assert cleaned.getexif()[274] == 6
        assert cleaned.getexif()[271] == "Camera make"
        assert "XML:com.adobe.xmp" not in cleaned.text


@pytest.mark.parametrize("extension", ["jpg", "png"])
def test_metadata_all_removes_color_profile_and_orientation(tmp_path, extension):
    from formatlas.metadata_tools import ALL_METADATA, clean_metadata

    source = tmp_path / f"tümü.{extension}"
    profile = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    with Image.new("RGB", (32, 24), "red") as image:
        image.save(source, exif=photo_exif(), icc_profile=profile)
    result = clean_metadata(source, remove=ALL_METADATA)
    with Image.open(result.destination) as cleaned, Image.open(source) as original:
        assert not cleaned.getexif()
        assert "icc_profile" not in cleaned.info
        assert cleaned.tobytes() == original.tobytes()
        assert original.getexif()[274] == 6
        assert original.info["icc_profile"] == profile
