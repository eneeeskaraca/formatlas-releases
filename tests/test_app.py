import gc
import os
import sys
import time

import pytest
from PIL import Image
from PySide6.QtCore import QCoreApplication, QEvent, QPoint, QPointF, QSettings, Qt
from PySide6.QtGui import QImage, QPainter, QPalette, QWheelEvent
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QCheckBox, QComboBox, QDialog, QFileDialog, QPushButton, QScrollArea
from shiboken6 import delete

from formatlas import app as app_module
from formatlas.app import MainWindow
from formatlas.theme import apply_theme


@pytest.fixture(scope="module")
def application():
    app = QApplication.instance() or QApplication([])
    apply_theme(app)
    yield app
    for widget in app.topLevelWidgets():
        widget.close()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    gc.collect()
    delete(app)


def wait_until_idle(window, application):
    deadline = time.monotonic() + 15
    while window.busy and time.monotonic() < deadline:
        application.processEvents()
        time.sleep(0.005)
    assert not window.busy


def test_wheel_scrolls_settings_without_changing_focused_inputs(application, monkeypatch):
    def exercise_window():
        window = next(widget for widget in application.topLevelWidgets() if isinstance(widget, MainWindow))
        try:
            window.resize(880, 600)
            application.processEvents()
            scroll = window.findChild(QScrollArea, "settingsScroll")
            bar = scroll.verticalScrollBar()
            spin = window.image_size_limit
            spin.setValue(4)
            combo = window.resize_mode
            combo.setCurrentIndex(1)
            slider = window.quality_slider

            for widget, value, change_key in (
                (spin, spin.value, Qt.Key.Key_Up),
                (combo, combo.currentIndex, Qt.Key.Key_Down),
                (slider, slider.value, Qt.Key.Key_Right),
            ):
                widget.setFocus()
                bar.setValue(0)
                before = value()
                pos = widget.rect().center()
                wheel = QWheelEvent(
                    QPointF(pos), QPointF(widget.mapToGlobal(pos)), QPoint(), QPoint(0, -120),
                    Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False,
                )
                QApplication.sendEvent(widget, wheel)
                assert value() == before
                assert bar.value() > 0
                QTest.keyClick(widget, change_key)
                assert value() != before
        finally:
            window.close()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        return 0

    monkeypatch.setattr(sys, "argv", ["Formatlas.exe"])
    monkeypatch.setattr(app_module, "QApplication", lambda arguments: application)
    monkeypatch.setattr(application, "exec", exercise_window)
    assert app_module.main() == 0


def test_amoled_toggle_persists_and_keeps_selected_file(application, monkeypatch, tmp_path):
    settings = QSettings(str(tmp_path / "theme.ini"), QSettings.Format.IniFormat)
    monkeypatch.setattr(app_module, "QSettings", lambda *args: settings)
    apply_theme(application, settings)
    source = tmp_path / "sample.png"
    Image.new("RGB", (16, 16)).save(source)
    window = MainWindow()
    window.show()
    try:
        window.settings_button.click()
        page = window.workspace_stack.currentWidget()
        theme = page.findChild(QComboBox, "appTheme")
        assert page.isVisible() and not page.isWindow()
        assert theme.currentText() == "Açık"
        assert application.palette().color(QPalette.ColorRole.Window).name() == "#f4f4f0"
        assert application.palette().color(QPalette.ColorRole.WindowText).name() == "#101114"
        window.add_files([source])
        window.table.selectRow(0)
        light_status = window.table.item(0, 2).foreground().color()
        theme.setCurrentText("Koyu")

        assert theme.currentText() == "Koyu"
        assert application.palette().color(QPalette.ColorRole.Window).name() == "#101114"
        assert application.palette().color(QPalette.ColorRole.WindowText).name() == "#f4f4f0"
        assert application.palette().color(QPalette.ColorRole.AlternateBase).name() == "#27292e"
        assert window.table.currentRow() == 0
        assert window.table.item(0, 2).foreground().color() != light_status
        assert window.entries[0].source == source

        apply_theme(application, settings)
        assert application.palette().color(QPalette.ColorRole.Window).name() == "#101114"

        theme.setCurrentText("Açık")
        assert theme.currentText() == "Açık"
        assert application.palette().color(QPalette.ColorRole.Window).name() == "#f4f4f0"
        assert window.table.item(0, 2).foreground().color() == light_status
    finally:
        window.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        apply_theme(application)


def test_windows_theme_follows_scheme_changes_and_keeps_legacy_theme(application, monkeypatch, tmp_path):
    settings = QSettings(str(tmp_path / "theme.ini"), QSettings.Format.IniFormat)
    settings.setValue("appearance/amoled", True)
    monkeypatch.setattr(app_module, "QSettings", lambda *args: settings)
    apply_theme(application, settings)
    window = MainWindow()
    window.show()
    hints = application.styleHints()
    windows_scheme = Qt.ColorScheme.Light
    try:
        window.settings_button.click()
        theme = window.workspace_stack.currentWidget().findChild(QComboBox, "appTheme")
        assert theme.currentText() == "Koyu"
        with monkeypatch.context() as system:
            system.setattr(hints, "colorScheme", lambda: windows_scheme)
            theme.setCurrentText("Windows temasını izle")
            assert theme.currentData() == "system"
            assert settings.value("appearance/theme") == "system"
            assert application.palette().color(QPalette.ColorRole.Window).name() == "#f4f4f0"

            windows_scheme = Qt.ColorScheme.Dark
            hints.colorSchemeChanged.emit(windows_scheme)
            application.processEvents()
            assert application.palette().color(QPalette.ColorRole.Window).name() == "#101114"

            theme.setCurrentText("Açık")
            hints.colorSchemeChanged.emit(windows_scheme)
            application.processEvents()
            assert application.palette().color(QPalette.ColorRole.Window).name() == "#f4f4f0"
    finally:
        window.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        apply_theme(application)


def test_default_output_is_used_for_images_and_can_be_overridden(application, monkeypatch, tmp_path):
    settings = QSettings(str(tmp_path / "output.ini"), QSettings.Format.IniFormat)
    monkeypatch.setattr(app_module, "QSettings", lambda *args: settings)
    source = tmp_path / "sample.png"
    Image.new("RGB", (16, 16)).save(source)
    output = tmp_path / "Ortak çıktı"
    output.mkdir()
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *args: str(output))
    window = MainWindow()
    window.show()
    try:
        window.settings_button.click()
        page = window.workspace_stack.currentWidget()
        folder_button = page.findChild(QPushButton, "chooseDefaultOutput")
        assert folder_button is not None
        folder_button.click()
        window.navigation_buttons["images"].click()
        assert window.output_field.text() == str(output)
        window.add_files([source])
        window.start_conversion()
        wait_until_idle(window, application)
        assert window.entries[0].result.destination.parent == output

        explicit = tmp_path / "explicit"
        window.set_output_directory(explicit)
        assert window.conversion_options().output_dir == explicit
        window.reset_output()
        assert window.conversion_options().output_dir == output
        window.settings_button.click()
        page.findChild(QPushButton, "resetDefaultOutput").click()
        window.navigation_buttons["images"].click()
        assert window.conversion_options().output_dir is None
    finally:
        window.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_explorer_menu_can_be_toggled_from_settings(application, monkeypatch, tmp_path):
    from formatlas import settings_window

    if sys.platform != "win32":
        pytest.skip("File Explorer menu is Windows-only")
    settings = QSettings(str(tmp_path / "explorer.ini"), QSettings.Format.IniFormat)
    monkeypatch.setattr(app_module, "QSettings", lambda *args: settings)
    registered = False

    def change_registration(enabled):
        nonlocal registered
        registered = enabled

    monkeypatch.setattr(settings_window, "explorer_menu_enabled", lambda: registered, raising=False)
    monkeypatch.setattr(settings_window, "set_current_explorer_menu", change_registration, raising=False)
    window = MainWindow()
    window.show()
    try:
        window.settings_button.click()
        toggle = window.workspace_stack.currentWidget().findChild(QCheckBox, "explorerMenu")
        assert toggle is not None and not toggle.isChecked()
        toggle.click()
        assert registered and toggle.isChecked()
        toggle.click()
        assert not registered and not toggle.isChecked()
    finally:
        window.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


@pytest.mark.parametrize(("choice", "expected"), [("archive", "archive"), ("last", "rename")])
def test_selected_or_last_workspace_opens_at_startup(application, monkeypatch, tmp_path, choice, expected):
    settings = QSettings(str(tmp_path / "startup.ini"), QSettings.Format.IniFormat)
    monkeypatch.setattr(app_module, "QSettings", lambda *args: settings)
    window = MainWindow()
    window.open_rename()
    window.settings_button.click()
    picker = window.workspace_stack.currentWidget().findChild(QComboBox, "startupWorkspace")
    try:
        assert picker is not None
        picker.setCurrentIndex(picker.findData(choice))
    finally:
        window.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    monkeypatch.setattr(sys, "argv", ["Formatlas.exe"])
    monkeypatch.setattr(app_module, "QApplication", lambda arguments: application)
    monkeypatch.setattr(application, "exec", lambda: 0)
    assert app_module.main() == 0
    window = next(widget for widget in application.topLevelWidgets() if isinstance(widget, MainWindow) and widget.isVisible())
    try:
        assert window.active_workspace == expected
        assert window.navigation_buttons[expected].isChecked()
    finally:
        window.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_settings_uses_shared_navigation_and_preserves_existing_workspaces(application, monkeypatch, tmp_path):
    from formatlas import settings_window

    settings = QSettings(str(tmp_path / "startup.ini"), QSettings.Format.IniFormat)
    monkeypatch.setattr(app_module, "QSettings", lambda *args: settings)
    startup_enabled = False

    def set_windows_startup(enabled):
        nonlocal startup_enabled
        startup_enabled = enabled

    monkeypatch.setattr(settings_window, "windows_startup_enabled", lambda: startup_enabled)
    monkeypatch.setattr(settings_window, "set_windows_startup", set_windows_startup)
    window = MainWindow()
    window.resize(880, 600)
    window.show()
    application.processEvents()
    try:
        window.open_rename()
        rename = window.workspace_stack.currentWidget()
        assert window.windowTitle() == "Formatlas"
        assert window.settings_button.isVisible()
        assert window.settings_button.accessibleName() == "Ayarlar"
        assert not window.sidebar_scroll.isAncestorOf(window.settings_button)
        window.settings_button.click()
        page = window.workspace_stack.currentWidget()
        assert window.workspace_heading.text() == "Ayarlar"
        assert window.settings_button.isChecked()
        assert not window.navigation_buttons["rename"].isChecked()
        assert [widget for widget in application.topLevelWidgets() if widget.isVisible()] == [window]
        startup = page.findChild(QCheckBox, "windowsStartup")
        minimized = page.findChild(QCheckBox, "startMinimized")
        assert not startup.isChecked() and not minimized.isChecked()
        startup.click()
        minimized.click()
        assert startup_enabled
        assert settings.value("startup/minimized", type=bool)
        window.navigation_buttons["rename"].click()
        assert window.workspace_stack.currentWidget() is rename
        assert not window.settings_button.isChecked()

        window.settings_button.click()
        assert window.workspace_stack.currentWidget() is page
        assert startup.isChecked() and minimized.isChecked()
        startup.click()
        assert not startup_enabled
    finally:
        window.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_settings_checks_for_update_and_shows_the_developer(application, monkeypatch, tmp_path):
    from PySide6.QtWidgets import QLabel, QProgressBar

    settings = QSettings(str(tmp_path / "updates.ini"), QSettings.Format.IniFormat)
    monkeypatch.setattr(app_module, "QSettings", lambda *_: settings)
    window = MainWindow()
    window.show()
    try:
        window.settings_button.click()
        page = window.workspace_stack.currentWidget()
        bar = page.findChild(QProgressBar, "updateProgress")
        percentages = page.findChild(QLabel, "updatePercentages")
        check = page.findChild(QPushButton, "checkForUpdates")
        assert check is not None and bar is not None and percentages is not None
        assert bar.isHidden() and percentages.isHidden()
        assert any(item.text() == "Geliştiren Enes Karaca" for item in page.findChildren(QLabel))
        assert page.findChild(QPushButton, "developerGitHub").text() == "@eneeeskaraca"
        assert not page.findChild(QCheckBox, "automaticUpdates").isChecked()

        from formatlas import update_controller
        from formatlas.updates import UpdateRelease

        release = UpdateRelease(version="9.0.0", url="https://github.com/", sha256="0" * 64, size=1)
        prepared = []
        visible_progress = []

        def prepare(item, *, progress, **_):
            for percent in (0, 42, 100):
                progress(percent)
            prepared.append(item)

        def record_progress():
            if bar.isVisible():
                status = page.findChild(QLabel, "updateStatus").text()
                visible_progress.append((bar.value(), percentages.text(), status))

        window.updates.changed.connect(record_progress)
        window.updates.can_install = True
        monkeypatch.setattr(update_controller, "check_for_update", lambda: release)
        monkeypatch.setattr(update_controller, "prepare_update", prepare)
        check.click()
        wait_until_idle(window.updates, application)
        assert "9.0.0" in page.findChild(QLabel, "updateStatus").text()
        assert prepared == []

        page.findChild(QPushButton, "prepareUpdate").click()
        wait_until_idle(window.updates, application)
        assert prepared == [release]
        assert any(value == 42 and "Kalan %58" in text for value, text, _ in visible_progress)
        assert (100, "İndirilen %100 · Kalan %0", "Formatlas 9.0.0 doğrulandı, paket hazırlanıyor…") in visible_progress
        assert bar.isHidden() and percentages.isHidden()
        assert "sonraki açılışta" in page.findChild(QLabel, "updateStatus").text()
    finally:
        window.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_automatic_update_setting_stages_without_opening_settings(application, monkeypatch, tmp_path):
    settings = QSettings(str(tmp_path / "updates.ini"), QSettings.Format.IniFormat)
    settings.setValue("updates/automatic", True)
    monkeypatch.setattr(app_module, "QSettings", lambda *_: settings)
    window = MainWindow()
    try:
        assert hasattr(window, "updates")
        from formatlas import update_controller
        from formatlas.updates import UpdateRelease

        release = UpdateRelease(version="9.0.0", url="https://github.com/", sha256="0" * 64, size=1)
        prepared = []
        statuses = []
        window.updates.changed.connect(lambda: statuses.append(window.updates.status))
        window.updates.can_install = True
        monkeypatch.setattr(update_controller, "check_for_update", lambda: release)
        monkeypatch.setattr(update_controller, "prepare_update", lambda item, **_: prepared.append(item))
        window.updates.start_automatic_checks()
        wait_until_idle(window.updates, application)
        assert prepared == [release]
        assert "Formatlas 9.0.0 indiriliyor ve hazırlanıyor…" in statuses
    finally:
        window.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


@pytest.mark.parametrize(("minimized", "with_file", "expected_minimized"), [
    (False, False, False), (True, False, True), (True, True, False),
])
def test_start_minimized_preserves_launch_with_file(application, monkeypatch, tmp_path,
                                                    minimized, with_file, expected_minimized):
    settings = QSettings(str(tmp_path / "startup.ini"), QSettings.Format.IniFormat)
    settings.setValue("startup/minimized", minimized)
    if with_file:
        settings.setValue("startup/workspace", "last")
        settings.setValue("startup/lastWorkspace", "rename")
    source = tmp_path / "image.png"
    source.touch()
    monkeypatch.setattr(app_module, "QSettings", lambda *args: settings)
    monkeypatch.setattr(sys, "argv", ["Formatlas.exe", *([str(source)] if with_file else [])])
    monkeypatch.setattr(app_module, "QApplication", lambda arguments: application)
    monkeypatch.setattr(application, "exec", lambda: 0)

    assert app_module.main() == 0
    window = next(widget for widget in application.topLevelWidgets() if isinstance(widget, MainWindow) and widget.isVisible())
    try:
        assert window.isMinimized() is expected_minimized
        assert [entry.source for entry in window.entries] == ([source.resolve()] if with_file else [])
        if with_file:
            assert window.active_workspace == settings.value("startup/lastWorkspace") == "images"
    finally:
        window.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_explorer_launch_opens_selected_video_in_media_queue(application, monkeypatch, tmp_path):
    from formatlas.media_window import MediaWindow

    video = tmp_path / "Çekim %20 (01).mp4"
    video.touch()
    settings = QSettings(str(tmp_path / "startup.ini"), QSettings.Format.IniFormat)
    settings.setValue("startup/minimized", True)
    settings.setValue("startup/workspace", "archive")
    monkeypatch.setattr(app_module, "QSettings", lambda *args: settings)
    monkeypatch.setattr(sys, "argv", ["Formatlas.exe", "--explorer-convert", str(video)])
    monkeypatch.setattr(app_module, "QApplication", lambda arguments: application)
    monkeypatch.setattr(application, "exec", lambda: 0)

    assert app_module.main() == 0
    windows = [widget for widget in application.topLevelWidgets() if widget.isVisible()]
    try:
        assert len(windows) == 1
        assert isinstance(windows[0], MainWindow)
        assert not windows[0].isMinimized()
        media = windows[0].findChild(MediaWindow)
        assert media is not None and media.isVisible() and not media.isWindow()
        assert media.paths == [video.resolve()]
        assert media.operation.currentData() == "convert"
        assert media.run_button.isEnabled()
    finally:
        for window in windows:
            window.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_explorer_recipe_runs_the_saved_choice_on_a_folder(application, monkeypatch, tmp_path):
    from dataclasses import replace

    from formatlas.recipes import SHARE_RECIPE, remember_explorer_recipe, save_recipe

    settings = QSettings(str(tmp_path / "preferences.ini"), QSettings.Format.IniFormat)
    recipe = replace(SHARE_RECIPE, name="Küçük baskı", format="PNG", max_edge=20, zip_output=False)
    save_recipe(settings, recipe)
    remember_explorer_recipe(settings, recipe)
    sources = tmp_path / "Tatil fotoğrafları (2026)"
    sources.mkdir()
    Image.new("RGB", (40, 30), "red").save(sources / "İlk fotoğraf.jpg")
    monkeypatch.setattr(sys, "argv", ["Formatlas.exe", "--explorer-recipe", str(sources)])
    monkeypatch.setattr(app_module, "QSettings", lambda *args: settings)
    monkeypatch.setattr(app_module, "QApplication", lambda arguments: application)

    def exercise_window():
        window = next(widget for widget in application.topLevelWidgets() if isinstance(widget, MainWindow) and widget.isVisible())
        try:
            assert window.active_workspace == "recipes"
            page = window.workspace_stack.currentWidget()
            assert not page.isWindow()
            assert page.profiles.currentData() == recipe
            application.processEvents()
            wait_until_idle(page, application)
            with Image.open(sources / "Formatlas" / "Küçük baskı" / "İlk fotoğraf.png") as output:
                assert output.size == (20, 15)
        finally:
            window.close()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        return 0

    monkeypatch.setattr(application, "exec", exercise_window)
    assert app_module.main() == 0


def test_recipe_workspace_saves_and_applies_an_edited_recipe(application, tmp_path, monkeypatch):
    from formatlas.recipes import explorer_recipe

    settings = QSettings(str(tmp_path / "preferences.ini"), QSettings.Format.IniFormat)
    monkeypatch.setattr(app_module, "QSettings", lambda *args: settings)
    window = MainWindow()
    window.show()
    source = tmp_path / "örnek.png"
    Image.new("RGB", (50, 40), "black").save(source)
    try:
        window.navigation_buttons["recipes"].click()
        page = window.workspace_stack.currentWidget()
        assert not page.isWindow() and not page.start_button.isEnabled()
        page.name.setText("Küçük paket")
        page.edge.setValue(25)
        page.save_button.click()
        page.pin_button.click()
        assert explorer_recipe(settings).name == "Küçük paket"
        page.add_paths([source])
        page.start_button.click()
        wait_until_idle(page, application)
        assert (tmp_path / "Formatlas" / "Küçük paket.zip").is_file()
        assert page.open_button.isVisible()
    finally:
        window.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_clipboard_paste_keeps_text_editors_and_exports_a_pixel_crop(application, monkeypatch, tmp_path):
    from PySide6.QtGui import QColor
    from PySide6.QtWidgets import QLineEdit

    settings = QSettings(str(tmp_path / "preferences.ini"), QSettings.Format.IniFormat)
    monkeypatch.setattr(app_module, "QSettings", lambda *args: settings)
    window = MainWindow()
    window.show()
    try:
        recipe_page = window.open_recipes()
        editor = recipe_page.findChild(QLineEdit)
        editor.clear()
        editor.setFocus()
        application.clipboard().setText("Tarif adı")
        QTest.keyClick(editor, Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
        assert editor.text() == "Tarif adı"
        assert window.active_workspace == "recipes"

        image = QImage(80, 60, QImage.Format.Format_RGBA8888)
        image.fill(QColor(42, 78, 120, 160))
        image.setDevicePixelRatio(2)
        application.clipboard().setImage(image)
        recipe_page.add_button.setFocus()
        QTest.keyClick(recipe_page.add_button, Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
        assert window.active_workspace == "clipboard"
        page = window.workspace_stack.currentWidget()
        assert not page.isWindow()
        assert page.canvas.image.size() == image.size()

        application.processEvents()
        bounds = page.canvas.image_bounds()
        start = QPointF(bounds.left() + bounds.width() * 0.25, bounds.top() + bounds.height() * 0.25).toPoint()
        end = QPointF(bounds.left() + bounds.width() * 0.75, bounds.top() + bounds.height() * 0.75).toPoint()
        QTest.mousePress(page.canvas, Qt.MouseButton.LeftButton, pos=start)
        QTest.mouseMove(page.canvas, end)
        QTest.mouseRelease(page.canvas, Qt.MouseButton.LeftButton, pos=end)
        assert page.canvas.region() == (20, 15, 40, 30)
        page.destination = tmp_path
        page.save_button.click()
        wait_until_idle(page, application)
        with Image.open(tmp_path / "Pano görseli.webp") as saved:
            assert saved.size == (40, 30)
            assert saved.getpixel((10, 10))[3] == 160
        assert [widget for widget in application.topLevelWidgets() if widget.isVisible()] == [window]
    finally:
        window.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_clipboard_can_send_the_image_to_a_saved_recipe(application, monkeypatch, tmp_path):
    from dataclasses import replace
    from zipfile import ZipFile

    from PySide6.QtGui import QColor
    from formatlas.recipes import SHARE_RECIPE, save_recipe

    settings = QSettings(str(tmp_path / "preferences.ini"), QSettings.Format.IniFormat)
    monkeypatch.setattr(app_module, "QSettings", lambda *args: settings)
    recipe = replace(SHARE_RECIPE, name="Pano denemesi", format="PNG", max_edge=20)
    save_recipe(settings, recipe)
    window = MainWindow()
    window.show()
    try:
        window.navigation_buttons["clipboard"].click()
        page = window.workspace_stack.currentWidget()
        assert not page.save_button.isEnabled()
        image = QImage(80, 60, QImage.Format.Format_RGBA8888)
        image.fill(QColor("blue"))
        application.clipboard().setImage(image)
        page.paste_button.click()
        page.recipes.setCurrentText(recipe.name)
        page.destination = tmp_path
        page.recipe_button.click()
        wait_until_idle(page, application)
        with ZipFile(tmp_path / "Pano denemesi.zip") as package:
            with package.open("Pano görseli.png") as file, Image.open(file) as saved:
                assert saved.size == (20, 15)
        assert sorted(path.name for path in tmp_path.iterdir()) == ["Pano denemesi.zip", "preferences.ini"]
    finally:
        window.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_clipboard_live_drag_crop_reset_empty_clipboard_and_unique_webp_names(application, monkeypatch, tmp_path):
    from PySide6.QtGui import QColor

    settings = QSettings(str(tmp_path / "preferences.ini"), QSettings.Format.IniFormat)
    monkeypatch.setattr(app_module, "QSettings", lambda *args: settings)
    window = MainWindow()
    window.show()
    try:
        page = window.open_clipboard()
        image = QImage(80, 60, QImage.Format.Format_RGBA8888)
        image.fill(QColor(18, 94, 160, 220))
        application.clipboard().setImage(image)
        page.paste_button.click()
        assert page.size_label.text() == "80 × 60 px"
        assert not page.reset_button.isEnabled()

        application.processEvents()
        bounds = page.canvas.image_bounds()
        start = QPointF(bounds.left() + bounds.width() * 0.25, bounds.top() + bounds.height() * 0.25).toPoint()
        end = QPointF(bounds.left() + bounds.width() * 0.75, bounds.top() + bounds.height() * 0.75).toPoint()
        QTest.mousePress(page.canvas, Qt.MouseButton.LeftButton, pos=start)
        QTest.mouseMove(page.canvas, end)
        assert page.size_label.text() == "40 × 30 px"
        assert not page.reset_button.isEnabled()
        QTest.mouseRelease(page.canvas, Qt.MouseButton.LeftButton, pos=end)
        assert page.reset_button.isEnabled()

        page.reset_button.click()
        assert page.canvas.region() is None
        assert page.size_label.text() == "80 × 60 px"
        assert not page.reset_button.isEnabled()

        application.clipboard().setText("Sadece metin")
        page.canvas.setFocus()
        QTest.keyClick(page.canvas, Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
        assert "Panoda yapıştırılabilecek bir görsel yok." in page.status.text()
        assert page.canvas.image.size() == image.size()

        page.destination = tmp_path
        page.save_button.click()
        wait_until_idle(page, application)
        page.save_button.click()
        wait_until_idle(page, application)
        assert (tmp_path / "Pano görseli.webp").is_file()
        assert (tmp_path / "Pano görseli (1).webp").is_file()
    finally:
        window.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_clipboard_readonly_paste_reloads_recipes_and_exports_cropped_folder_recipe(application, monkeypatch, tmp_path):
    from PySide6.QtGui import QColor

    settings = QSettings(str(tmp_path / "preferences.ini"), QSettings.Format.IniFormat)
    monkeypatch.setattr(app_module, "QSettings", lambda *args: settings)
    window = MainWindow()
    window.show()
    try:
        window.open_clipboard()
        recipe_page = window.open_recipes()
        recipe_page.name.setText("Klasör tarifi")
        recipe_page.format.setCurrentIndex(recipe_page.format.findData("JPG"))
        recipe_page.edge.setValue(24)
        recipe_page.zip_output.setChecked(False)
        recipe_page.save_button.click()

        window.navigation_buttons["images"].click()
        window.output_field.setFocus()
        image = QImage(100, 80, QImage.Format.Format_RGBA8888)
        image.fill(QColor(64, 140, 88, 255))
        application.clipboard().setImage(image)
        QTest.keyClick(window.output_field, Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)

        assert window.active_workspace == "clipboard"
        page = window.workspace_stack.currentWidget()
        assert page.recipes.findText("Klasör tarifi") >= 0

        application.processEvents()
        bounds = page.canvas.image_bounds()
        start = QPointF(bounds.left() + bounds.width() * 0.2, bounds.top() + bounds.height() * 0.125).toPoint()
        end = QPointF(bounds.left() + bounds.width() * 0.8, bounds.top() + bounds.height() * 0.625).toPoint()
        QTest.mousePress(page.canvas, Qt.MouseButton.LeftButton, pos=start)
        QTest.mouseMove(page.canvas, end)
        QTest.mouseRelease(page.canvas, Qt.MouseButton.LeftButton, pos=end)
        assert page.canvas.region() == (20, 10, 60, 40)

        page.recipes.setCurrentText("Klasör tarifi")
        page.destination = tmp_path
        page.recipe_button.click()
        wait_until_idle(page, application)

        output_folder = tmp_path / "Klasör tarifi"
        assert page.output == output_folder
        assert page.open_button.isVisible()
        with Image.open(output_folder / "Pano görseli.jpg") as saved:
            assert saved.size == (24, 16)
    finally:
        window.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_clipboard_cancellation_does_not_publish_partial_output(application, monkeypatch, tmp_path):
    from PySide6.QtGui import QColor
    from formatlas import clipboard_window

    real_convert = clipboard_window.convert_image

    def slow_convert(*args, **kwargs):
        time.sleep(0.15)
        return real_convert(*args, **kwargs)

    monkeypatch.setattr(clipboard_window, "convert_image", slow_convert)
    settings = QSettings(str(tmp_path / "preferences.ini"), QSettings.Format.IniFormat)
    monkeypatch.setattr(app_module, "QSettings", lambda *args: settings)
    window = MainWindow()
    window.show()
    try:
        page = window.open_clipboard()
        image = QImage(60, 40, QImage.Format.Format_RGBA8888)
        image.fill(QColor("teal"))
        application.clipboard().setImage(image)
        page.paste_button.click()
        destination = tmp_path / "output"
        destination.mkdir()
        page.destination = destination
        page.save_button.click()
        page.cancel()
        wait_until_idle(page, application)

        assert page.status.text() == "İşlem durduruldu."
        assert page.output is None
        assert not page.open_button.isVisible()
        assert list(destination.iterdir()) == []
    finally:
        window.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_compact_navigation_scrolls_to_programmatically_opened_workspace(application):
    window = MainWindow()
    window.resize(880, 600)
    window.show()
    application.processEvents()
    try:
        scroll = window.sidebar.findChild(QScrollArea)
        assert scroll.verticalScrollBar().maximum() > 0
        scroll.verticalScrollBar().setValue(0)
        window.open_rename()
        application.processEvents()
        selected = window.navigation_buttons["rename"]
        viewport = scroll.viewport()
        assert viewport.rect().contains(selected.mapTo(viewport, selected.rect().center()))
    finally:
        window.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_image_progress_updates_the_existing_queue_row(application, tmp_path):
    window = MainWindow()
    first, second = (tmp_path / name for name in ("first.png", "second.png"))
    Image.new("RGB", (30, 20), "black").save(first)
    Image.new("RGB", (30, 20), "white").save(second)
    try:
        window.add_files([first, second])
        second_item = window.table.item(1, 0)
        second_remove = window.table.cellWidget(1, 3)
        window.table.selectRow(1)
        window._started(0)
        assert window.table.item(0, 2).text() == "İşleniyor"
        window._failed(0, "Dosya artık okunamıyor.")
        assert window.table.item(0, 2).toolTip() == "Dosya artık okunamıyor."
        assert window.table.item(1, 0) is second_item
        assert window.table.cellWidget(1, 3) is second_remove
        assert window.table.currentRow() == 1
    finally:
        window.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_workspace_navigation_keeps_one_window_and_preserves_queue(application, monkeypatch, tmp_path):
    from formatlas.archive_window import ArchiveWindow
    from formatlas.media_window import MediaWindow

    monkeypatch.setattr(QDialog, "exec", lambda self: pytest.fail("A new workspace dialog opened"))
    window = MainWindow()
    window.show()
    video = tmp_path / "örnek.mp4"
    video.touch()

    def select(name):
        next(button for button in window.findChildren(QPushButton) if button.accessibleName() == name).click()

    try:
        select("Video ve ses")
        media = window.findChild(MediaWindow)
        assert media.isVisible() and not media.isWindow()
        media.add_paths([video])
        select("Arşiv")
        assert window.findChild(ArchiveWindow).isVisible()
        assert not media.isVisible()
        select("Video ve ses")
        assert window.findChildren(MediaWindow) == [media]
        assert media.isVisible() and media.paths == [video.resolve()]
        select("Görseller")
        assert window.add_button.isVisible() and window.settings_button.isVisible()
        assert [widget for widget in application.topLevelWidgets() if widget.isVisible()] == [window]
    finally:
        window.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_logo_pack_workspace_exports_checked_formats(application, tmp_path):
    from zipfile import ZipFile

    window = MainWindow()
    window.show()
    source = tmp_path / "mark.png"
    Image.new("RGBA", (50, 30), (25, 40, 210, 255)).save(source)
    try:
        window.navigation_buttons["logo_pack"].click()
        page = window.workspace_stack.currentWidget()
        assert page.isVisible() and not page.isWindow()
        assert not page.export_button.isEnabled()

        page.load_source(source)
        deadline = time.monotonic() + 15
        while page.worker is not None and time.monotonic() < deadline:
            application.processEvents()
            time.sleep(0.005)
        assert page.worker is None
        assert page.export_button.isEnabled()
        for name, option in page.formats.items():
            option.setChecked(name == "png")
        page.export_button.click()
        deadline = time.monotonic() + 15
        while page.worker is not None and time.monotonic() < deadline:
            application.processEvents()
            time.sleep(0.005)
        assert page.worker is None
        assert page.open_button.isVisible()
        with ZipFile(tmp_path / "Formatlas" / "mark-logo-paketi.zip") as package:
            assert package.namelist() == ["logo.png"]
        assert [widget for widget in application.topLevelWidgets() if widget.isVisible()] == [window]
    finally:
        window.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_metadata_workspace_cleans_images_in_a_single_window(application, monkeypatch, tmp_path):
    from PIL import PngImagePlugin
    from PySide6.QtWidgets import QFileDialog

    window = MainWindow()
    window.show()
    source = tmp_path / "paylaş.png"
    exif = Image.Exif()
    exif[271] = "Private camera"
    exif[274] = 6
    pnginfo = PngImagePlugin.PngInfo()
    pnginfo.add_text("Title", "Private note")
    Image.new("RGB", (35, 40), "black").save(source, exif=exif, pnginfo=pnginfo)
    try:
        window.navigation_buttons["metadata"].click()
        page = window.workspace_stack.currentWidget()
        assert page.isVisible() and not page.isWindow()
        assert not page.start_button.isEnabled()
        page.add_paths([source, source])
        assert page.table.rowCount() == 1
        assert not page.options["icc"].isChecked()
        assert not page.options["orientation"].isChecked()
        page.clear_selection_button.click()
        assert not page.start_button.isEnabled()
        page.options["text"].click()
        page.start_button.click()
        wait_until_idle(page, application)
        assert page.table.item(0, 2).text() == "PNG metin alanları"
        assert page.open_button.isVisible()
        with Image.open(tmp_path / "Formatlas" / "paylaş-temiz.png") as cleaned:
            assert "Title" not in cleaned.info
            assert cleaned.getexif()[271] == "Private camera"
        page.select_all_button.click()
        assert all(control.isChecked() for control in page.options.values())
        assert page.appearance_hint.isVisible()
        assert page.start_button.isEnabled()
        page.start_button.click()
        wait_until_idle(page, application)
        with Image.open(tmp_path / "Formatlas" / "paylaş-temiz (1).png") as cleaned:
            assert not cleaned.getexif()
        other_folder = tmp_path / "diğer"
        other_folder.mkdir()
        monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *args: str(other_folder))
        page.choose_output()
        assert page.start_button.isEnabled()
        page.start_button.click()
        wait_until_idle(page, application)
        assert (other_folder / "paylaş-temiz.png").is_file()
        with Image.open(source) as original:
            assert original.getexif()[271] == "Private camera"
        assert [widget for widget in application.topLevelWidgets() if widget.isVisible()] == [window]
    finally:
        window.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_tools_open_and_archive_extraction_runs_in_dialog(application, tmp_path):
    import wave
    import zipfile

    from formatlas.archive_tools import ExtractionError, archive_backend
    from formatlas.archive_window import ArchiveWindow
    from formatlas.media import MediaError, media_tool
    from formatlas.media_window import MediaWindow

    try:
        archive_backend()
    except ExtractionError as error:
        pytest.skip(str(error))
    parent = MainWindow()
    media = MediaWindow(parent)
    media.operation.setCurrentIndex(media.operation.findData("trim"))
    assert not media.timing.isHidden()
    assert media.region_settings.isHidden()
    try:
        media_tool("ffmpeg")
        media_tool("ffprobe")
    except MediaError:
        pass
    else:
        audio = tmp_path / "örnek.wav"
        with wave.open(str(audio), "wb") as sample:
            sample.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
            sample.writeframes(b"\0" * 16000)
        media.add_paths([audio])
        media.format.setCurrentIndex(media.format.findData("flac"))
        media.end_time.setValue(0.25)
        media.start()
        deadline = time.monotonic() + 15
        while media.worker is not None and time.monotonic() < deadline:
            application.processEvents()
            time.sleep(0.005)
        assert media.worker is None
        assert len(media.outputs) == 1
        assert media.outputs[0].suffix == ".flac"
    media.close()
    archive = ArchiveWindow(parent)
    source = tmp_path / "örnek.zip"
    with zipfile.ZipFile(source, "w") as zipped:
        zipped.writestr("test.txt", b"OK")
    archive.add_paths([source])
    archive.start()
    deadline = time.monotonic() + 15
    while archive.worker is not None and time.monotonic() < deadline:
        application.processEvents()
        time.sleep(0.005)
    assert archive.worker is None
    assert (archive.latest_output / "test.txt").read_bytes() == b"OK"
    archive.close()
    parent.close()


def test_queue_processes_valid_file_after_corrupt_file(application, tmp_path):
    broken = tmp_path / "broken.heic"
    broken.write_bytes(b"broken")
    valid = tmp_path / "valid.heic"
    with Image.new("RGB", (64, 64), "green") as image:
        image.save(valid, format="HEIF")
    window = MainWindow()
    window.add_files([broken, valid, valid])
    assert len(window.entries) == 2
    assert window.convert_button.isEnabled()
    window.start_conversion()
    assert not window.settings_body.isEnabled()
    assert not window.clear_button.isEnabled()
    wait_until_idle(window, application)
    assert [entry.status for entry in window.entries] == ["Hata", "Tamamlandı"]
    assert window.entries[1].result.destination.is_file()
    assert window.convert_button.isEnabled()  # Başarısız dosya yeniden denenebilir.
    assert window.settings_body.isEnabled()
    window.close()


def test_image_queue_completion_can_notify_about_partial_failure(application, tmp_path, monkeypatch):
    from formatlas import queue_completion

    notices = []
    monkeypatch.setattr(queue_completion.QSystemTrayIcon, "isSystemTrayAvailable", staticmethod(lambda: False))
    monkeypatch.setattr(queue_completion, "_report", lambda owner, message: notices.append((owner, message)))
    broken = tmp_path / "broken.png"
    broken.write_bytes(b"invalid")
    valid = tmp_path / "valid.png"
    Image.new("RGB", (8, 8), "white").save(valid)

    window = MainWindow()
    window.add_files([valid, broken])
    window.queue_completion.setCurrentIndex(window.queue_completion.findData("notify"))
    window.start_conversion()
    wait_until_idle(window, application)
    assert notices == [(window, "1 dosya dönüştürüldü. 1 dosyada hata var.")]
    window.close()


@pytest.mark.skipif(os.name != "nt", reason="Windows kapatma seçeneği")
def test_queue_shutdown_only_when_successful_and_can_be_cancelled(application, monkeypatch):
    from PySide6.QtCore import QThread
    from PySide6.QtWidgets import QWidget

    from formatlas import queue_completion

    shutdowns, notices = [], []
    monkeypatch.setattr(queue_completion, "_shutdown", lambda: shutdowns.append(True))
    monkeypatch.setattr(queue_completion, "_report", lambda owner, message: notices.append(message))
    owner = MainWindow()
    selector = owner.queue_completion

    def complete(*, cancelled=False, succeeded=True):
        selector.setCurrentIndex(selector.findData("shutdown"))
        selector.begin()
        selector.complete("Hazır", cancelled=cancelled, all_succeeded=succeeded)
        assert selector.currentIndex() == 0
        return next((dialog for dialog in owner.findChildren(queue_completion.ShutdownCountdown) if dialog.isVisible()), None)

    assert complete(cancelled=True) is None
    assert complete(succeeded=False) is None
    pending = complete()
    assert pending is not None and pending.seconds_left == 30
    pending.reject()
    assert not pending.timer.isActive() and not shutdowns

    another_tool = QWidget(owner)
    another_tool.worker = QThread()
    monkeypatch.setattr(another_tool.worker, "isRunning", lambda: True)
    assert complete() is None
    assert len(notices) == 1

    monkeypatch.setattr(another_tool.worker, "isRunning", lambda: False)
    another_tool.voice_worker = QThread()
    monkeypatch.setattr(another_tool.voice_worker, "isRunning", lambda: True)
    assert complete() is None
    assert len(notices) == 2
    monkeypatch.setattr(another_tool.voice_worker, "isRunning", lambda: False)
    pending = complete()
    assert pending is not None
    monkeypatch.setattr(another_tool.worker, "isRunning", lambda: True)
    pending._tick()
    assert not pending.timer.isActive() and not shutdowns and len(notices) == 3
    another_tool.close()
    monkeypatch.setattr(another_tool.worker, "isRunning", lambda: False)

    pending = complete()
    assert pending is not None
    for _ in range(29):
        pending._tick()
    assert pending.seconds_left == 1 and not shutdowns
    pending._tick()
    assert not pending.timer.isActive() and shutdowns == [True]
    owner.close()


def test_png_disables_quality_and_retains_value(application):
    window = MainWindow()
    window.quality_slider.setValue(76)
    png_button = next(button for button in window.format_group.buttons() if button.property("format") == "PNG")
    png_button.click()
    assert not window.quality_slider.isEnabled()
    assert window.quality_value.text() == "Kayıpsız"
    jpg_button = next(button for button in window.format_group.buttons() if button.property("format") == "JPG")
    jpg_button.click()
    assert window.quality_slider.isEnabled()
    assert window.quality_slider.value() == 76
    window.close()


def test_image_adjustment_dialog_previews_and_applies_without_changing_alpha(application, tmp_path):
    from PySide6.QtCore import QTimer

    source = tmp_path / "saydam.png"
    with Image.new("RGBA", (40, 32), (30, 70, 124, 137)) as image:
        image.save(source)
    window = MainWindow()
    window.add_files([source])
    png = next(button for button in window.format_group.buttons() if button.property("format") == "PNG")
    png.click()
    previews = []
    deadline = time.monotonic() + 6

    def apply_when_ready():
        dialog = application.activeModalWidget()
        if dialog is None:
            return
        if dialog.preview is None:
            if time.monotonic() < deadline:
                QTimer.singleShot(20, apply_when_ready)
            else:
                dialog.reject()
            return
        dialog.brightness.setValue(140)
        dialog.saturation.setValue(0)
        dialog.render_preview()
        previews.append(dialog.before.pixmap().toImage() != dialog.after.pixmap().toImage())
        dialog.accept()

    try:
        QTimer.singleShot(0, apply_when_ready)
        window.photo_button.click()
        assert previews == [True]
        assert window.photo_adjustments.brightness == 1.4
        window.start_conversion()
        wait_until_idle(window, application)
        with Image.open(window.entries[0].result.destination) as adjusted:
            red, green, blue, alpha = adjusted.getpixel((20, 16))
            assert red == green == blue and red > 50
            assert alpha == 137
        svg = next(button for button in window.format_group.buttons() if button.property("format") == "SVG")
        svg.click()
        assert window.photo_button.isHidden()
    finally:
        window.close()


def test_image_queue_opens_with_order_and_all_conversion_settings(application, tmp_path, monkeypatch):
    from formatlas import app as app_module
    from formatlas.converter import ConversionOptions, ResizeOptions
    from formatlas.photo_adjustments import PhotoAdjustments

    sources = [tmp_path / name for name in ("İkinci.png", "Birinci.png")]
    for index, source in enumerate(sources):
        Image.new("RGB", (40, 30), (20 + index * 45, 80, 145)).save(source)
    document = tmp_path / "Fotoğraflar.fmtqueue"
    options = ConversionOptions(
        "JPG", tmp_path / "Çıktı", 82, True, ResizeOptions("pixels", width=24),
        rotation=90, mirror="horizontal", max_output_bytes=1024 * 24,
        adjustments=PhotoAdjustments(brightness=1.18, sharpness=1.2),
    )
    monkeypatch.setattr(app_module, "choose_queue_file", lambda parent, *, save: document)

    original = MainWindow()
    original.add_files(sources)
    original.restore_conversion_options(options)
    original.save_plan_action.trigger()
    assert document.is_file()
    original.close()

    loaded = MainWindow()
    try:
        loaded.load_queue()
        assert [entry.source for entry in loaded.entries] == sources
        assert loaded.conversion_options() == options
        loaded.start_conversion()
        wait_until_idle(loaded, application)
        assert all(entry.result.destination.parent == options.output_dir for entry in loaded.entries)
        assert [(entry.result.width, entry.result.height) for entry in loaded.entries] == [(24, 32), (24, 32)]

        document.write_text('{"formatlas_queue":1,"kind":"images","files":["x.png"],"options":{"resize":false}}',
                            encoding="utf-8")
        loaded.load_queue()
        assert [entry.source for entry in loaded.entries] == sources
        assert all(entry.result for entry in loaded.entries)
    finally:
        loaded.close()


def test_icon_hides_single_size_settings_and_creates_multisize_output(application, tmp_path):
    source = tmp_path / "logo.png"
    with Image.new("RGBA", (60, 40), (0, 120, 70, 128)) as image:
        image.save(source)
    window = MainWindow()
    window.add_files([source])
    window.resize_mode.setCurrentIndex(window.resize_mode.findData("pixels"))
    window.resize_width.setValue(28)
    window.metadata_check.setChecked(True)
    formats = {button.property("format"): button for button in window.format_group.buttons()}
    formats["ICO"].click()
    assert window.quality_settings.isHidden()
    assert window.resize_section.isHidden()
    assert window.metadata_section.isHidden()
    window.start_conversion()
    wait_until_idle(window, application)
    result = window.entries[0].result
    assert result.destination.suffix == ".ico"
    assert (result.width, result.height) == (256, 256)
    formats["AVIF"].click()
    assert not window.quality_settings.isHidden()
    assert not window.resize_section.isHidden()
    assert window.resize_width.value() == 28
    assert window.metadata_check.isChecked()
    window.close()


def test_cancellation_stops_remaining_jobs_and_leaves_them_ready(application, tmp_path, monkeypatch):
    import formatlas.app as app_module
    real_convert = app_module.convert_image

    def slow_convert(*args):
        time.sleep(0.1)
        return real_convert(*args)

    monkeypatch.setattr(app_module, "convert_image", slow_convert)
    paths = []
    for index in range(4):
        path = tmp_path / f"{index}.png"
        with Image.new("RGB", (16, 16), "blue") as image:
            image.save(path)
        paths.append(path)
    window = MainWindow()
    window.add_files(paths)
    window.start_conversion()
    window.cancel_conversion()
    wait_until_idle(window, application)
    assert sum(entry.status == "Tamamlandı" for entry in window.entries) <= 1
    assert any(entry.status == "Hazır" for entry in window.entries)
    assert not any(entry.status == "İşleniyor" for entry in window.entries)
    assert window.convert_button.isEnabled()
    window.close()


def test_resize_modes_and_batch_output(application, tmp_path):
    paths = []
    for name, size in [("large", (400, 200)), ("small", (40, 20))]:
        path = tmp_path / f"{name}.png"
        with Image.new("RGB", size, "blue") as image:
            image.save(path)
        paths.append(path)
    window = MainWindow()
    assert window.resize_mode.currentData() == "original"
    assert window.resize_details.isHidden()
    window.resize_mode.setCurrentIndex(window.resize_mode.findData("percent"))
    assert window.resize_aspect.isHidden()
    assert window.resize_values.currentIndex() == 1
    window.resize_mode.setCurrentIndex(window.resize_mode.findData("pixels"))
    window.resize_width.setValue(100)
    window.resize_height.setValue(100)
    assert window.resize_aspect.isChecked()
    assert window.resize_no_upscale.isChecked()
    window.add_files(paths)
    window.start_conversion()
    wait_until_idle(window, application)
    assert [(entry.result.width, entry.result.height) for entry in window.entries] == [(100, 50), (40, 20)]
    assert "100 × 50 px" in window.table.item(0, 2).toolTip()
    window.close()


def test_invalid_pixel_dimensions_do_not_start_batch(application, tmp_path):
    source = tmp_path / "valid.png"
    with Image.new("RGB", (40, 20), "red") as image:
        image.save(source)
    window = MainWindow()
    window.add_files([source])
    window.resize_mode.setCurrentIndex(window.resize_mode.findData("pixels"))
    window.resize_width.setValue(0)
    window.resize_height.setValue(0)
    window.start_conversion()
    assert not window.busy
    assert "En az bir piksel" in window.notice.text()
    window.resize_width.setValue(20)
    window.resize_aspect.setChecked(False)
    window.start_conversion()
    assert not window.busy
    assert "birlikte girin" in window.notice.text()
    assert not (tmp_path / "Formatlas").exists()
    window.close()


def test_percentage_selection_reaches_conversion_engine(application, tmp_path):
    source = tmp_path / "valid.png"
    with Image.new("RGB", (80, 40), "red") as image:
        image.save(source)
    window = MainWindow()
    window.add_files([source])
    window.resize_mode.setCurrentIndex(window.resize_mode.findData("percent"))
    window.resize_percent.setValue(150)
    assert "orijinal boyut korunur" in window.resize_hint.text()
    window.resize_no_upscale.setChecked(False)
    window.start_conversion()
    wait_until_idle(window, application)
    assert (window.entries[0].result.width, window.entries[0].result.height) == (120, 60)
    window.close()


@pytest.mark.parametrize("rotate", [False, True])
def test_svg_exact_batch_renders_identical_pixels(application, tmp_path, rotate):
    source = tmp_path / "örnek.png"
    with Image.new("RGBA", (3, 2)) as png:
        png.putdata([(3, 7, 11, 0), (70, 80, 90, 20), (56, 71, 255, 255),
                     (255, 255, 255, 255), (255, 128, 0, 187), (99, 3, 6, 255)])
        png.save(source)
    window = MainWindow()
    window.add_files([source])
    svg_button = next(button for button in window.format_group.buttons() if button.property("format") == "SVG")
    svg_button.click()
    assert not window.svg_settings.isHidden()
    assert window.svg_mode.currentData() == "exact"
    if rotate:
        window.rotation.setCurrentIndex(window.rotation.findData(90))
        window.mirror.setCurrentIndex(window.mirror.findData("horizontal"))
    window.start_conversion()
    wait_until_idle(window, application)
    result = window.entries[0].result
    renderer = QSvgRenderer(str(result.destination))
    assert renderer.isValid()
    surface = QImage(result.width, result.height, QImage.Format.Format_ARGB32_Premultiplied)
    surface.fill(0)
    painter = QPainter(surface)
    try:
        renderer.render(painter)
    finally:
        painter.end()
    if rotate:
        with Image.open(source) as png, png.transpose(Image.Transpose.TRANSPOSE) as transformed:
            expected = tmp_path / "rotated.png"
            transformed.save(expected)
    else:
        expected = source
    original = QImage(str(expected)).convertToFormat(surface.format())
    assert bytes(surface.bits()) == bytes(original.bits())
    window.close()


@pytest.mark.parametrize("available", [True, False])
def test_minimize_uses_tray_only_when_available(application, monkeypatch, available):
    tray = app_module.QSystemTrayIcon
    monkeypatch.setattr(tray, "isSystemTrayAvailable", staticmethod(lambda: available))
    window = MainWindow()
    try:
        window.showMaximized()
        application.processEvents()
        window.showMinimized()
        application.processEvents()
        assert window.isHidden() is available
        assert window.tray_icon.isVisible() is available
        if available:
            window.tray_icon.activated.emit(tray.ActivationReason.Context)
            assert window.isHidden()
            window.tray_icon.activated.emit(tray.ActivationReason.Trigger)
            application.processEvents()
            assert window.isVisible() and window.isMaximized() and not window.isMinimized()
        assert window.close()
        assert not window.tray_icon.isVisible()
    finally:
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_start_in_tray_and_exit_from_menu(application, monkeypatch):
    monkeypatch.setattr(app_module.QSystemTrayIcon, "isSystemTrayAvailable", staticmethod(lambda: True))
    window = MainWindow()
    window.showMinimized()
    application.processEvents()
    assert window.isHidden() and window.tray_icon.isVisible()
    window.tray_icon.contextMenu().actions()[-1].trigger()
    assert not window.tray_icon.isVisible()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_second_launch_restores_same_window_and_forwards_files(application, tmp_path, monkeypatch):
    from formatlas.instance import LaunchServer

    monkeypatch.setattr(app_module.QSystemTrayIcon, "isSystemTrayAvailable", staticmethod(lambda: True))
    primary = LaunchServer(tmp_path)
    import subprocess

    def forward(*arguments):
        # Keep the primary event loop responsive while the second process sends its request.
        child = subprocess.Popen([
            sys.executable, "-c",
            "import sys; from pathlib import Path; from PySide6.QtCore import QCoreApplication; "
            "from formatlas.instance import LaunchServer; app = QCoreApplication([]); "
            "sys.exit(int(LaunchServer(Path(sys.argv[1])).start_or_forward(sys.argv[2:])))",
            str(tmp_path), *arguments,
        ])
        deadline = time.monotonic() + 10
        while child.poll() is None and time.monotonic() < deadline:
            application.processEvents()
            time.sleep(0.005)
        assert child.wait(timeout=1) == 0

    window = MainWindow()
    source = tmp_path / "Küçük örnek.png"
    Image.new("RGB", (4, 4), "blue").save(source)
    try:
        assert primary.start_or_forward([])
        primary.requested.connect(window.handle_launch)
        window.showMinimized()
        application.processEvents()
        assert window.isHidden()
        forward(str(source))
        deadline = time.monotonic() + 3
        while not window.entries and time.monotonic() < deadline:
            application.processEvents()
        assert window.isVisible() and not window.isMinimized()
        assert [entry.source for entry in window.entries] == [source.resolve()]
        window.showMinimized()
        application.processEvents()
        forward()
        deadline = time.monotonic() + 3
        while window.isHidden() and time.monotonic() < deadline:
            application.processEvents()
        assert window.isVisible() and not window.isMinimized()
        assert len(window.entries) == 1
    finally:
        primary.close()
        primary.lock.unlock()
        window.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_legacy_registration_sync_shows_apply_button_without_running_msi(application, tmp_path, monkeypatch):
    from formatlas import update_controller
    from formatlas.updates import UpdateRelease

    settings = QSettings(str(tmp_path / "sync.ini"), QSettings.Format.IniFormat)
    monkeypatch.setattr(app_module, "QSettings", lambda *_: settings)
    window = MainWindow()
    window.show()
    try:
        window.settings_button.click()
        page = window.workspace_stack.currentWidget()
        job = window.updates
        job.can_install = True
        release = UpdateRelease(update_controller.__version__, "https://github.com/", "a"*64, 4)
        path = tmp_path / "Formatlas-Setup.msi"
        monkeypatch.setattr(update_controller, "check_for_update", lambda: release)
        monkeypatch.setattr(update_controller, "needs_registration_update", lambda: True)
        monkeypatch.setattr(update_controller, "prepare_update", lambda *args, **kwargs: path)
        job.finish_legacy_upgrade()
        wait_until_idle(job, application)
        assert job.installer == (release, path)
        assert page.apply_update.isVisible() and page.check_update.isHidden()
        assert not settings.contains("updates/lastCheck")
        assert not job.automatic
        assert not job.relaunch
    finally:
        window.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_apply_update_button_requests_relaunch_on_close(application, tmp_path, monkeypatch):
    from formatlas.updates import UpdateRelease

    settings = QSettings(str(tmp_path / "apply.ini"), QSettings.Format.IniFormat)
    monkeypatch.setattr(app_module, "QSettings", lambda *_: settings)
    window = MainWindow()
    window.show()
    try:
        window.settings_button.click()
        page = window.workspace_stack.currentWidget()
        release = UpdateRelease("9.0.0", "https://github.com/", "a" * 64, 4)
        window.updates.installer = (release, tmp_path / "Formatlas-9.0.0-Setup.msi")
        window.updates.changed.emit()
        assert page.apply_update.isVisible()
        assert not window.updates.relaunch

        page.apply_update.click()
        assert window.updates.relaunch is True
        assert not window.isVisible()
    finally:
        window.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
