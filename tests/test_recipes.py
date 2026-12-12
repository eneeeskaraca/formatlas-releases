from dataclasses import replace
from io import BytesIO
from zipfile import ZipFile

import pytest
from PIL import Image, ImageCms


def test_share_recipe_resizes_cleans_and_packs_colliding_photos(tmp_path):
    from formatlas.recipes import SHARE_RECIPE, run_recipe

    sources = [tmp_path / name for name in ("gezi.jpg", "gezi.png", "Maße.png", "Masse.png")]
    exif = Image.Exif()
    exif[271] = "Private camera"
    for source in sources:
        with Image.new("RGB", (1800, 900), "blue") as image:
            image.save(source, exif=exif)
    before = [path.read_bytes() for path in sources]
    result = run_recipe(SHARE_RECIPE, sources)
    assert result.output == tmp_path / "Formatlas" / "Paylaşıma hazırla.zip"
    assert list(result.output.parent.iterdir()) == [result.output]
    assert [path.read_bytes() for path in sources] == before
    with ZipFile(result.output) as package:
        assert len(package.namelist()) == 4
        assert len({name.casefold() for name in package.namelist()}) == 4
        for name in package.namelist():
            assert name.endswith(".webp")
            with Image.open(BytesIO(package.read(name))) as output:
                assert output.size == (1600, 800)
                assert not output.getexif()


def test_custom_recipe_keeps_selected_metadata_and_can_publish_a_numbered_folder(tmp_path):
    from formatlas.recipes import SHARE_RECIPE, run_recipe

    source = tmp_path / "örnek.jpg"
    exif = Image.Exif()
    exif[271] = "Camera"
    exif[274] = 6
    xmp = b'<x xmlns:tiff="http://ns.adobe.com/tiff/1.0/" tiff:Orientation="6" creator="author"/>'
    profile = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    with Image.new("RGB", (40, 30), "red") as image:
        image.save(source, exif=exif, xmp=xmp, icc_profile=profile)
    recipe = replace(
        SHARE_RECIPE, name="Baskı", format="PNG", zip_output=False, numbered=True,
        remove_exif=False, remove_xmp=False, remove_icc=True,
    )
    result = run_recipe(recipe, [source])
    file = result.output / "örnek-001.png"
    with Image.open(file) as output:
        assert output.size == (30, 40)
        assert output.getexif()[271] == "Camera"
        assert 274 not in output.getexif()
        assert "icc_profile" not in output.info
        assert "author" in output.text["XML:com.adobe.xmp"]
        assert 'Orientation="6"' not in output.text["XML:com.adobe.xmp"]


def test_recipe_failure_and_cancel_leave_existing_outputs_intact(tmp_path):
    from formatlas.recipes import RecipeCancelled, RecipeError, SHARE_RECIPE, run_recipe

    source = tmp_path / "iyi.png"
    bad = tmp_path / "bozuk.png"
    with Image.new("RGB", (40, 30), "red") as image:
        image.save(source)
    bad.write_bytes(b"not a PNG")
    destination = tmp_path / "out"
    destination.mkdir()
    prior = destination / "Paylaşıma hazırla.zip"
    prior.write_bytes(b"old ZIP")
    with pytest.raises(RecipeError, match="bozuk.png"):
        run_recipe(SHARE_RECIPE, [source, bad], destination)
    with pytest.raises(RecipeCancelled):
        run_recipe(SHARE_RECIPE, [source], destination, cancelled=lambda: True)
    assert list(destination.iterdir()) == [prior]
    assert prior.read_bytes() == b"old ZIP"


def test_saved_recipes_and_explorer_choice_survive_reopening(tmp_path):
    from PySide6.QtCore import QSettings

    from formatlas.recipes import SHARE_RECIPE, explorer_recipe, read_recipes, remember_explorer_recipe, save_recipe

    file = str(tmp_path / "recipes.ini")
    config = QSettings(file, QSettings.Format.IniFormat)
    first = replace(SHARE_RECIPE, name="Albüm", quality=79)
    second = replace(SHARE_RECIPE, name="Arşiv", numbered=True)
    save_recipe(config, first)
    save_recipe(config, second)
    remember_explorer_recipe(config, second)
    reopened = QSettings(file, QSettings.Format.IniFormat)
    assert set(read_recipes(reopened)) == {first, second}
    assert explorer_recipe(reopened) == second


def test_recipe_keeps_tiff_camera_metadata_when_selected(tmp_path):
    from formatlas.recipes import SHARE_RECIPE, run_recipe

    source = tmp_path / "kamera.tiff"
    exif = Image.Exif()
    exif[271] = "Camera make"
    exif[34665] = {36867: "2026:12:08 12:00:00"}
    with Image.new("RGB", (40, 30), "red") as image:
        image.save(source, exif=exif.tobytes())
    recipe = replace(SHARE_RECIPE, remove_exif=False, zip_output=False, max_edge=20)
    result = run_recipe(recipe, [source])
    with Image.open(result.output / "kamera.webp") as output:
        assert output.getexif()[271] == "Camera make"
        assert output.getexif().get_ifd(34665)[36867] == "2026:12:08 12:00:00"


def test_recipe_removes_xmp_and_icc_tags_even_when_retaining_exif(tmp_path):
    from formatlas.recipes import SHARE_RECIPE, run_recipe

    source = tmp_path / "etiket.jpg"
    exif = Image.Exif()
    exif[271] = "Camera"
    exif[700] = b"private xmp"
    exif[34675] = b"private ICC"
    with Image.new("RGB", (40, 30), "red") as image:
        image.save(source, exif=exif)
    recipe = replace(SHARE_RECIPE, format="PNG", remove_exif=False, remove_icc=True, zip_output=False)
    result = run_recipe(recipe, [source])
    with Image.open(result.output / "etiket.png") as output:
        tags = output.getexif()
        assert tags[271] == "Camera"
        assert 700 not in tags and 34675 not in tags
