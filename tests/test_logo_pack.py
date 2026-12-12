from io import BytesIO
from xml.etree import ElementTree
from zipfile import ZipFile

import pytest
from PIL import Image, ImageDraw, PngImagePlugin
from PySide6.QtCore import QByteArray
from PySide6.QtGui import QImage, QPainter
from PySide6.QtSvg import QSvgRenderer


def test_logo_pack_recovers_antialiasing_without_a_light_outline(tmp_path):
    from formatlas.logo_pack import prepare_logo

    source = tmp_path / "Logo.png"
    with Image.new("RGB", (50, 50), "#f4f4f0") as image:
        draw = ImageDraw.Draw(image)
        draw.rectangle((8, 8, 41, 41), fill=(164, 164, 162))
        draw.rectangle((9, 9, 40, 40), fill=(16, 17, 20))
        image.save(source)
    with prepare_logo(source, remove_background=True) as logo:
        assert logo.getpixel((0, 0))[:3] == (16, 17, 20)
        assert 75 < logo.getpixel((0, 0))[3] < 105
        assert logo.getpixel((10, 10)) == (16, 17, 20, 255)


def test_logo_pack_crops_the_background_and_exports_all_selected_assets(tmp_path):
    from formatlas.logo_pack import export_logo_pack, prepare_logo

    source = tmp_path / "Yeni Logo.png"
    metadata = PngImagePlugin.PngInfo()
    metadata.add_text("Description", "Private metadata")
    with Image.new("RGB", (160, 120), "#f4f4f0") as image:
        draw = ImageDraw.Draw(image)
        draw.rectangle((30, 30, 129, 89), fill="#101114")
        draw.rectangle((65, 49, 94, 70), fill="#f4f4f0")
        image.save(source, pnginfo=metadata)
    original = source.read_bytes()

    with prepare_logo(source, remove_background=True) as logo:
        assert logo.size == (100, 60)
        assert logo.getpixel((49, 29))[3] == 0
        output = export_logo_pack(logo, source, None, {"png", "svg", "favicon", "ico"})

    assert source.read_bytes() == original
    assert output == tmp_path / "Formatlas" / "Yeni Logo-logo-paketi.zip"
    with ZipFile(output) as package:
        assert set(package.namelist()) == {
            "logo.png", "logo.svg", "favicon-16.png", "favicon-32.png", "logo.ico",
        }
        with Image.open(BytesIO(package.read("logo.png"))) as png:
            assert png.mode == "RGBA" and png.size == (100, 60)
            assert "Description" not in png.info
            assert png.getpixel((49, 29))[3] == 0
        svg = package.read("logo.svg")
        root = ElementTree.fromstring(svg)
        assert root.find(".//{http://www.w3.org/2000/svg}path") is not None
        assert root.find(".//{http://www.w3.org/2000/svg}image") is None
        assert (root.get("width"), root.get("height")) == ("100", "60")
        renderer = QSvgRenderer(QByteArray(svg))
        raster = QImage(100, 60, QImage.Format.Format_ARGB32_Premultiplied)
        raster.fill(0)
        painter = QPainter(raster)
        renderer.render(painter)
        painter.end()
        assert raster.pixelColor(10, 10).alpha() == 255
        assert raster.pixelColor(49, 29).alpha() == 0
        with Image.open(BytesIO(package.read("logo.ico"))) as ico:
            assert ico.ico.sizes() == {(size, size) for size in (16, 24, 32, 48, 64, 128, 256)}
            assert ico.ico.getimage((16, 16)).getpixel((0, 0))[3] == 0
            with Image.open(BytesIO(package.read("favicon-16.png"))) as favicon:
                assert favicon.size == (16, 16)
                assert favicon.tobytes() == ico.ico.getimage((16, 16)).tobytes()
        with Image.open(BytesIO(package.read("favicon-32.png"))) as favicon:
            assert favicon.size == (32, 32)


def test_logo_pack_preserves_alpha_and_existing_archives(tmp_path):
    from formatlas.logo_pack import export_logo_pack, prepare_logo

    source = tmp_path / "Logo.PNG"
    with Image.new("RGBA", (100, 100)) as image:
        ImageDraw.Draw(image).rectangle((15, 25, 84, 74), fill=(10, 20, 230, 160))
        image.save(source)
    prior = tmp_path / "Logo-logo-paketi.zip"
    prior.write_bytes(b"earlier export")
    with prepare_logo(source, remove_background=True) as logo:
        assert logo.size == (70, 50)
        assert logo.getpixel((0, 0)) == (10, 20, 230, 160)
        output = export_logo_pack(logo, source, tmp_path, {"png"})
    assert prior.read_bytes() == b"earlier export"
    assert output.name == "Logo-logo-paketi (1).zip"
    with ZipFile(output) as package:
        assert package.namelist() == ["logo.png"]


def test_logo_pack_keeps_pale_details_on_a_uniform_background(tmp_path):
    from formatlas.logo_pack import prepare_logo

    source = tmp_path / "pale.png"
    with Image.new("RGB", (120, 60), "white") as image:
        draw = ImageDraw.Draw(image)
        draw.rectangle((10, 10, 44, 49), fill="red")
        draw.rectangle((60, 10, 109, 49), fill="#f4f4f4")
        image.save(source)
    with prepare_logo(source, remove_background=True) as logo:
        assert logo.size == (100, 40)
        assert logo.getpixel((62, 15)) == (244, 244, 244, 255)
        assert logo.getpixel((43, 15))[3] == 0


def test_logo_pack_failed_vector_does_not_leave_a_zip(tmp_path, monkeypatch):
    from formatlas import logo_pack

    source = tmp_path / "Logo.png"
    destination = tmp_path / "out"
    destination.mkdir()

    def fail_vector(*args):
        raise ValueError("Vektör oluşturulamadı.")

    monkeypatch.setattr(logo_pack, "write_traced_svg", fail_vector)
    with Image.new("RGBA", (32, 32), "black") as image:
        with pytest.raises(ValueError, match="Vektör oluşturulamadı"):
            logo_pack.export_logo_pack(image, source, destination, {"png", "svg"})
    assert list(destination.iterdir()) == []


def test_logo_pack_exports_a_visible_single_pixel_vector(tmp_path):
    from formatlas.logo_pack import export_logo_pack

    with Image.new("RGBA", (1, 1), (20, 30, 40, 160)) as logo:
        output = export_logo_pack(logo, tmp_path / "pixel.png", tmp_path, {"svg"})
    with ZipFile(output) as package:
        assert b'fill="#141e28"' in package.read("logo.svg")
        renderer = QSvgRenderer(QByteArray(package.read("logo.svg")))
    raster = QImage(5, 5, QImage.Format.Format_ARGB32_Premultiplied)
    raster.fill(0)
    painter = QPainter(raster)
    renderer.render(painter)
    painter.end()
    assert abs(raster.pixelColor(2, 2).alpha() - 160) <= 1


@pytest.mark.parametrize("size", ((1, 2), (2, 1)))
def test_logo_pack_exports_a_visible_one_pixel_wide_vector(tmp_path, size):
    from formatlas.logo_pack import export_logo_pack

    with Image.new("RGBA", size, (255, 0, 0, 255)) as logo:
        output = export_logo_pack(logo, tmp_path / "thin.png", tmp_path, {"svg"})
    with ZipFile(output) as package:
        renderer = QSvgRenderer(QByteArray(package.read("logo.svg")))
    raster = QImage(size[0] * 10, size[1] * 10, QImage.Format.Format_ARGB32_Premultiplied)
    raster.fill(0)
    with QPainter(raster) as painter:
        renderer.render(painter)
    assert raster.pixelColor(3, 3).getRgb() == (255, 0, 0, 255)
    assert raster.pixelColor(raster.width() - 4, raster.height() - 4).getRgb() == (255, 0, 0, 255)
