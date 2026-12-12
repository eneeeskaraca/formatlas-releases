import gc
from importlib import import_module
from types import SimpleNamespace

import pytest
from PIL import Image
from PySide6.QtCore import QCoreApplication, QEvent, QSettings
from PySide6.QtWidgets import QApplication
from shiboken6 import delete


def test_output_folder_accepts_only_absolute_paths(tmp_path):
    from formatlas.output_preferences import default_output_directory

    settings = QSettings(str(tmp_path / "preferences.ini"), QSettings.Format.IniFormat)
    assert default_output_directory(settings) is None

    settings.setValue("output/defaultDirectory", "relative/output")
    assert default_output_directory(settings) is None

    expected = tmp_path / "Çıktılar"
    settings.setValue("output/defaultDirectory", str(expected))
    assert default_output_directory(settings) == expected


@pytest.fixture(scope="module")
def application():
    existing = QApplication.instance()
    app = existing or QApplication([])
    yield app
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    gc.collect()
    if existing is None:
        delete(app)


@pytest.mark.parametrize(("module", "class_name"), [
    ("archive_window", "ArchiveWindow"),
    ("capture_window", "CaptureWindow"),
    ("download_window", "DownloadWindow"),
    ("logo_pack_window", "LogoPackWindow"),
    ("metadata_window", "MetadataWindow"),
    ("optical_window", "DiscWindow"),
    ("pdf_window", "PdfWindow"),
])
def test_output_location_tracks_preference_until_user_chooses_folder(
    module, class_name, application, tmp_path, monkeypatch,
):
    workspace = import_module(f"formatlas.{module}")
    window_type = getattr(workspace, class_name)
    settings = QSettings(str(tmp_path / "preferences.ini"), QSettings.Format.IniFormat)
    original = tmp_path / "original"
    updated = tmp_path / "updated"
    explicit = tmp_path / "explicit"
    settings.setValue("output/defaultDirectory", str(original))

    window = window_type(None, output_settings=settings)
    try:
        assert str(original) in window.location.text()
        settings.setValue("output/defaultDirectory", str(updated))
        window.refresh_output_location()
        assert str(updated) in window.location.text()

        monkeypatch.setattr(workspace, "QFileDialog", SimpleNamespace(getExistingDirectory=lambda *_: str(explicit)))
        window.choose_output()
        settings.remove("output/defaultDirectory")
        window.refresh_output_location()
        assert str(explicit) in window.location.text()
    finally:
        delete(window)


def test_recipe_job_uses_the_preference_captured_at_start(application, tmp_path):
    from formatlas.recipe_window import RecipeWindow

    settings = QSettings(str(tmp_path / "preferences.ini"), QSettings.Format.IniFormat)
    original = tmp_path / "original"
    updated = tmp_path / "updated"
    settings.setValue("output/defaultDirectory", str(original))
    source = tmp_path / "source.png"
    Image.new("RGB", (8, 8), "red").save(source)
    window = RecipeWindow(None, settings)
    try:
        window.add_paths([source])
        window.start()
        assert window.worker is not None
        settings.setValue("output/defaultDirectory", str(updated))
        window.refresh_output_location()
        assert window.worker.wait(5000)
        application.processEvents()
        assert window.output is not None
        assert window.output.parent == original
        assert not updated.exists()
    finally:
        if window.worker is not None:
            window.cancel()
            window.worker.wait(5000)
            application.processEvents()
        delete(window)


def test_media_queue_does_not_store_the_global_default(application, tmp_path, monkeypatch):
    from formatlas.media_plan import load_media_plan
    from formatlas.media_window import MediaWindow

    settings = QSettings(str(tmp_path / "preferences.ini"), QSettings.Format.IniFormat)
    output = tmp_path / "preference"
    settings.setValue("output/defaultDirectory", str(output))
    source = tmp_path / "source.mp4"
    source.touch()
    plan_file = tmp_path / "example.fmtqueue"
    monkeypatch.setattr("formatlas.media_window.choose_queue_file", lambda *_, **__: plan_file)

    window = MediaWindow(None, profile_settings=settings)
    try:
        window.add_paths([source])
        assert window.conversion_options()[0].output_dir == output
        window.save_queue()
        assert load_media_plan(plan_file).output_dir is None

        explicit = tmp_path / "explicit"
        directory_picker = SimpleNamespace(getExistingDirectory=lambda *_: str(explicit))
        monkeypatch.setattr("formatlas.media_window.QFileDialog", directory_picker)
        window.choose_output()
        window.save_queue()
        window.reset_output()
        window.load_queue()
        assert window.conversion_options()[0].output_dir == explicit
    finally:
        delete(window)
