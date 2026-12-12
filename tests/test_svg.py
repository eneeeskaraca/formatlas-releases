import base64
import struct
import xml.etree.ElementTree as ET
import zlib
from io import BytesIO

import pytest
from PIL import Image, ImageCms, ImageDraw, PngImagePlugin

from formatlas.converter import ConversionError, ConversionOptions, ResizeOptions, convert_image

SVG = "{http://www.w3.org/2000/svg}"
XLINK = "{http://www.w3.org/1999/xlink}"


def embedded_png(path):
    root = ET.parse(path).getroot()
    uri = root.find(f"{SVG}image").attrib[f"{XLINK}href"]
    prefix, encoded = uri.split(",", 1)
    assert prefix == "data:image/png;base64"
    return root, base64.b64decode(encoded, validate=True)


def test_exact_svg_keeps_original_16_bit_rgb_png_bytes(tmp_path):
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    source = tmp_path / "rgb16.png"
    pixels = struct.pack(">B6H", 0, 513, 21777, 32688, 65535, 65534, 65530)
    png = b"\x89PNG\r\n\x1a\n" + b"".join([
        chunk(b"IHDR", struct.pack(">IIBBBBB", 2, 1, 16, 2, 0, 0, 0)),
        chunk(b"sRGB", b"\x00"), chunk(b"IDAT", zlib.compress(pixels)), chunk(b"IEND", b""),
    ])
    source.write_bytes(png)
    result = convert_image(source, ConversionOptions("SVG"))
    root, payload = embedded_png(result.destination)
    assert payload == png
    assert root.get("viewBox") == "0 0 2 1"
    assert source.read_bytes() == png


@pytest.mark.parametrize("keep_metadata", [False, True])
def test_exact_svg_retains_profile_alpha_and_exif_orientation(tmp_path, keep_metadata):
    source = tmp_path / "oriented.png"
    profile = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    with Image.new("RGBA", (30, 20), (20, 90, 170, 123)) as png:
        png.putpixel((0, 0), (250, 25, 60, 255))
        metadata = PngImagePlugin.PngInfo()
        metadata.add_text("Description", "Private text")
        exif = png.getexif()
        exif[274] = 6
        exif[271] = "Camera"
        png.save(source, pnginfo=metadata, icc_profile=profile, exif=exif)
        expected = png.tobytes()
    result = convert_image(source, ConversionOptions("SVG", keep_metadata=keep_metadata, resize=ResizeOptions("percent", percent=50)))
    root, payload = embedded_png(result.destination)
    assert (result.width, result.height) == (10, 15)
    assert root.get("viewBox") == "0 0 20 30"
    assert root.find(f"{SVG}image").get("transform") == "matrix(0 1 -1 0 20 0)"
    with Image.open(BytesIO(payload)) as png:
        assert png.tobytes() == expected
        assert png.info["icc_profile"] == profile
        assert png.getexif().get(274) is None
        assert png.getexif().get(271) == ("Camera" if keep_metadata else None)
        assert "Description" not in png.info


def test_exact_svg_uses_default_frame_of_animated_png(tmp_path):
    source = tmp_path / "animation.png"
    with Image.new("RGBA", (16, 16), "red") as red, Image.new("RGBA", (16, 16), "blue") as blue:
        red.save(source, save_all=True, append_images=[blue], duration=100)
    result = convert_image(source, ConversionOptions("SVG"))
    assert result.multiple_frames
    _, payload = embedded_png(result.destination)
    with Image.open(BytesIO(payload)) as png:
        assert png.n_frames == 1
        assert png.getpixel((0, 0)) == (255, 0, 0, 255)


def test_vector_svg_has_editable_color_and_mono_paths(tmp_path):
    source = tmp_path / "renkli ikon.png"
    with Image.new("RGBA", (160, 80)) as png:
        draw = ImageDraw.Draw(png)
        draw.rounded_rectangle((5, 5, 70, 70), radius=8, fill="red")
        draw.ellipse((85, 10, 147, 72), fill="blue")
        draw.ellipse((104, 30, 128, 50), fill=(0, 0, 0, 0))
        png.save(source)

    def fills(mode):
        result = convert_image(source, ConversionOptions("SVG", svg_mode=mode))
        root = ET.parse(result.destination).getroot()
        assert root.get("viewBox") == "0 0 160 80"
        assert root.find(f".//{SVG}image") is None
        return {path.attrib["fill"].lower() for path in root.findall(f".//{SVG}path")}

    assert {"#ff0000", "#0000ff"} <= fills("color")
    assert fills("mono") == {"#000000"}


def test_invalid_svg_input_does_not_publish_output(tmp_path):
    source = tmp_path / "broken.png"
    with Image.new("RGB", (20, 10), "red") as png:
        png.save(source)
    content = bytearray(source.read_bytes())
    content[-1] ^= 1  # Damage the IEND CRC after the valid image samples.
    source.write_bytes(content)
    with pytest.raises(ConversionError, match="bütünlük"):
        convert_image(source, ConversionOptions("SVG"))
    assert list((tmp_path / "Formatlas").iterdir()) == []
