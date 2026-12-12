import ast
import ctypes
import gc
import os
import string
import subprocess
import sys
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image
from PySide6.QtCore import QCoreApplication, QEvent, QLocale, QSettings
from PySide6.QtWidgets import QApplication, QComboBox
from shiboken6 import delete

from formatlas import app as app_module
from formatlas import explorer_menu
from formatlas.app import MainWindow
from formatlas.converter import ConversionError, ConversionOptions, convert_image
from formatlas.i18n import (
    LANGUAGE_OVERRIDE, LANGUAGE_SETTING, apply_language, current_language, language_preference, resolve_language,
    set_language, system_language, tr, trn,
)
from formatlas.locale_en import MESSAGES
from formatlas.recipes import SHARE_RECIPE, RecipeError, run_recipe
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


def test_english_catalog_covers_every_source_key_and_placeholders():
    formatlas_dir = Path(__file__).resolve().parents[1] / "formatlas"
    tr_keys: set[str] = set()
    trn_keys: set[str] = set()
    tc_keys: set[tuple[str, str]] = set()
    n_keys: set[str] = set()
    bad_fstrings = []

    for path in sorted(formatlas_dir.glob("*.py")):
        if path.name in ("i18n.py", "locale_en.py"):
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)):
                continue
            fn = node.func.id
            if fn not in ("tr", "trn", "tc", "N_") or not node.args:
                continue
            if fn == "tc":
                if len(node.args) >= 2 and all(isinstance(a, ast.Constant) and isinstance(a.value, str) for a in node.args[:2]):
                    tc_keys.add((node.args[0].value, node.args[1].value))
                continue
            arg0 = node.args[0]
            if isinstance(arg0, ast.JoinedStr):
                bad_fstrings.append((path.name, node.lineno, fn))
            elif isinstance(arg0, ast.Constant) and isinstance(arg0.value, str):
                if fn == "tr":
                    tr_keys.add(arg0.value)
                elif fn == "trn":
                    trn_keys.add(arg0.value)
                else:
                    n_keys.add(arg0.value)

    assert not bad_fstrings, f"f-strings passed directly to tr/trn/N_: {bad_fstrings}"

    all_simple = tr_keys | trn_keys | n_keys
    missing = sorted(k for k in all_simple if k not in MESSAGES)
    assert not missing, f"Missing English translations: {missing[:20]}"

    missing_ctx = sorted(k for k in tc_keys if k not in MESSAGES and k[1] not in MESSAGES)
    assert not missing_ctx, f"Missing contextual English translations: {missing_ctx}"

    def field_names(template: str) -> set[str]:
        return {name for _, name, _, _ in string.Formatter().parse(template) if name is not None}

    for key in sorted(trn_keys):
        value = MESSAGES[key]
        assert isinstance(value, tuple) and len(value) == 2, f"trn key must map to (singular, plural): {key!r}"
        for form in value:
            assert form.strip(), f"Empty plural form for {key!r}"
            assert field_names(form) == field_names(key), f"Placeholder mismatch for {key!r} -> {form!r}"

    for key in sorted(tr_keys | n_keys):
        value = MESSAGES[key]
        forms = value if isinstance(value, tuple) else (value,)
        for form in forms:
            assert form.strip(), f"Empty translation for {key!r}"
            assert field_names(form) == field_names(key), f"Placeholder mismatch for {key!r} -> {form!r}"


def test_language_resolution_follows_windows_and_env_override(monkeypatch, tmp_path):
    settings = QSettings(str(tmp_path / "prefs.ini"), QSettings.Format.IniFormat)
    assert language_preference(settings) == "system"

    monkeypatch.delenv(LANGUAGE_OVERRIDE, raising=False)
    monkeypatch.setattr(QLocale, "system", staticmethod(lambda: QLocale("en_US")))
    assert system_language() == "en"
    assert resolve_language("system") == "en"
    assert apply_language(settings) == "en"
    assert current_language() == "en"

    monkeypatch.setattr(QLocale, "system", staticmethod(lambda: QLocale("tr_TR")))
    assert system_language() == "tr"
    assert apply_language(settings) == "tr"
    assert current_language() == "tr"

    settings.setValue(LANGUAGE_SETTING, "en")
    assert apply_language(settings) == "en"
    assert current_language() == "en"

    monkeypatch.setenv(LANGUAGE_OVERRIDE, "tr")
    assert apply_language(settings) == "tr"
    assert current_language() == "tr"


def test_settings_switches_language_live_across_workspaces_and_persists(application, monkeypatch, tmp_path):
    settings = QSettings(str(tmp_path / "preferences.ini"), QSettings.Format.IniFormat)
    monkeypatch.setattr(app_module, "QSettings", lambda *args: settings)
    monkeypatch.setattr(app_module, "explorer_menu_enabled", lambda: False)
    source = tmp_path / "örnek.png"
    Image.new("RGB", (24, 24), "navy").save(source)

    window = MainWindow()
    window.show()
    try:
        window.add_files([source])
        assert window.workspace_heading.text() == "Görseller"
        assert window.convert_button.text() == "1 dosyayı dönüştür"
        assert window.table.item(0, 2).text() == "Hazır"

        media = window.open_media()
        recipes = window.open_recipes()
        window.open_clipboard()
        window.open_rename()
        window.open_settings()
        settings_page = window.pages["settings"]
        rename_page = window.pages["rename"]
        clipboard_page = window.pages["clipboard"]

        assert settings_page.startup_heading.text() == "Başlangıç"
        assert rename_page.first_number_label.text() == "Başlangıç"
        assert media.watermark_position.itemText(media.watermark_position.findData("center")) == "Orta"
        assert recipes.profiles.itemText(0) == "Paylaşıma hazırla"

        language_combo = settings_page.findChild(QComboBox, "appLanguage")
        assert language_combo is not None
        language_combo.setCurrentIndex(language_combo.findData("en"))
        application.processEvents()

        assert current_language() == "en"
        assert settings.value(LANGUAGE_SETTING, "", type=str) == "en"
        assert window.workspace_heading.text() == "Settings"
        assert window.navigation_buttons["images"].text() == "Images"
        assert window.navigation_buttons["media"].text() == "Video and audio"
        assert window.navigation_buttons["clipboard"].text() == "Clipboard Image"
        assert window.convert_button.text() == "Convert 1 file"
        assert window.count.text() == "1 file"
        assert window.table.item(0, 2).text() == "Ready"
        assert window.table.horizontalHeaderItem(0).text() == "File name"
        assert settings_page.startup_heading.text() == "Startup"
        assert rename_page.first_number_label.text() == "Start at"
        assert media.watermark_position.itemText(media.watermark_position.findData("center")) == "Center"
        assert recipes.profiles.itemText(0) == "Prepare for sharing"
        assert clipboard_page.recipes.itemText(0) == "Prepare for sharing"
        tray_actions = [a.text() for a in window.tray_icon.contextMenu().actions() if not a.isSeparator()]
        assert tray_actions == ["Open Formatlas", "Quit"]

        # Switch back to Turkish live
        language_combo.setCurrentIndex(language_combo.findData("tr"))
        application.processEvents()
        assert current_language() == "tr"
        assert window.workspace_heading.text() == "Ayarlar"
        assert window.convert_button.text() == "1 dosyayı dönüştür"
        assert window.table.item(0, 2).text() == "Hazır"
        assert settings_page.startup_heading.text() == "Başlangıç"
        assert rename_page.first_number_label.text() == "Başlangıç"
        assert media.watermark_position.itemText(media.watermark_position.findData("center")) == "Orta"
        assert recipes.profiles.itemText(0) == "Paylaşıma hazırla"
    finally:
        window.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_language_switch_updates_enabled_explorer_menu_labels(application, monkeypatch, tmp_path):
    class FakeRegistry:
        HKEY_CURRENT_USER = object()
        REG_SZ = 1
        KEY_QUERY_VALUE = 1

        def __init__(self):
            self.keys = {}

        def OpenKey(self, root, path, reserved=0, access=KEY_QUERY_VALUE):
            if path not in self.keys:
                raise FileNotFoundError(path)
            return nullcontext(path)

        def CreateKey(self, root, path):
            self.keys.setdefault(path, {})
            return nullcontext(path)

        def SetValueEx(self, path, name, reserved, kind, value):
            self.keys[path][name] = value

        def DeleteKey(self, root, path):
            del self.keys[path]

    registry = FakeRegistry()
    monkeypatch.setitem(sys.modules, "winreg", registry)
    shell32 = SimpleNamespace(SHChangeNotify=lambda *_: None)
    monkeypatch.setattr(ctypes, "windll", SimpleNamespace(shell32=shell32), raising=False)
    monkeypatch.setattr(sys, "platform", "win32")

    video_verb = r"Software\Classes\SystemFileAssociations\.mp4\shell\Formatlas.Convert"
    folder_verb = r"Software\Classes\Directory\shell\Formatlas.Recipe"

    explorer_menu.set_current_explorer_menu(True)
    assert registry.keys[video_verb][None] == "Formatlas ile çevir"
    assert registry.keys[folder_verb][None] == "Formatlas tarifini uygula"

    settings = QSettings(str(tmp_path / "preferences.ini"), QSettings.Format.IniFormat)
    monkeypatch.setattr(app_module, "QSettings", lambda *args: settings)
    window = MainWindow()
    try:
        window.open_settings()
        language_combo = window.pages["settings"].findChild(QComboBox, "appLanguage")
        language_combo.setCurrentIndex(language_combo.findData("en"))
        application.processEvents()
        assert registry.keys[video_verb][None] == "Convert with Formatlas"
        assert registry.keys[folder_verb][None] == "Apply Formatlas recipe"
    finally:
        window.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_engine_errors_and_cli_work_in_english(tmp_path):
    set_language("en")
    assert tr("Dosya ekle") == "Add files"
    assert trn("{count} dosya dönüştürüldü.", 1) == "1 file converted."
    assert trn("{count} dosya dönüştürüldü.", 3) == "3 files converted."

    with pytest.raises(ConversionError, match="not found"):
        convert_image(tmp_path / "missing.png", ConversionOptions("JPG"))

    with pytest.raises(RecipeError, match="at least one image"):
        run_recipe(SHARE_RECIPE, [])

    env = {**os.environ, LANGUAGE_OVERRIDE: "en"}
    help_cli = subprocess.run(
        [sys.executable, "-m", "formatlas", "--cli", "--help"],
        capture_output=True, text=True, encoding="utf-8", env=env, check=True,
    )
    assert "image converter" in help_cli.stdout.lower()
    assert "Target width; maximum bound when keeping aspect ratio" in help_cli.stdout

    help_media = subprocess.run(
        [sys.executable, "-m", "formatlas", "--media", "convert", "--help"],
        capture_output=True, text=True, encoding="utf-8", env=env, check=True,
    )
    assert "video and audio" in help_media.stdout.lower()

    missing_cli = subprocess.run(
        [sys.executable, "-m", "formatlas", "--cli", str(tmp_path / "missing.png"), "--format", "jpg"],
        capture_output=True, text=True, encoding="utf-8", env=env,
    )
    assert missing_cli.returncode != 0
    assert "No supported images found." in missing_cli.stderr
