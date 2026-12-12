import ctypes
import sys
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import pytest

from formatlas import explorer_menu

VIDEO_VERB = r"Software\Classes\SystemFileAssociations\.mp4\shell\Formatlas.Convert"
IMAGE_VERB = r"Software\Classes\SystemFileAssociations\.jpg\shell\Formatlas.Recipe"
FOLDER_VERB = r"Software\Classes\Directory\shell\Formatlas.Recipe"
UNRELATED_VERB = r"Software\Classes\Directory\shell\Unrelated"


class FakeRegistry:
    HKEY_CURRENT_USER = object()
    REG_SZ = 1
    KEY_QUERY_VALUE = 1

    def __init__(self):
        self.keys = {UNRELATED_VERB: {None: "Other action"}}
        self.blocked = set()
        self.failed_writes = set()
        self.notifications = []

    def _check(self, root, path):
        assert root is self.HKEY_CURRENT_USER
        if path in self.blocked:
            raise PermissionError(path)

    def OpenKey(self, root, path, reserved=0, access=KEY_QUERY_VALUE):
        self._check(root, path)
        if path not in self.keys:
            raise FileNotFoundError(path)
        return nullcontext(path)

    def CreateKey(self, root, path):
        self._check(root, path)
        self.keys.setdefault(path, {})
        return nullcontext(path)

    def SetValueEx(self, path, name, reserved, kind, value):
        assert kind == self.REG_SZ
        if path in self.failed_writes:
            raise PermissionError(path)
        self.keys[path][name] = value

    def DeleteKey(self, root, path):
        self._check(root, path)
        if any(key.startswith(path + "\\") for key in self.keys):
            raise OSError("The key has a subkey.")
        if path not in self.keys:
            raise FileNotFoundError(path)
        del self.keys[path]

    def command(self, verb):
        return self.keys[verb + r"\command"][None]


@pytest.fixture
def registry(monkeypatch):
    registry = FakeRegistry()
    monkeypatch.setitem(sys.modules, "winreg", registry)
    shell32 = SimpleNamespace(SHChangeNotify=lambda event, *_: registry.notifications.append(event))
    monkeypatch.setattr(ctypes, "windll", SimpleNamespace(shell32=shell32), raising=False)
    monkeypatch.setattr(sys, "platform", "win32")
    return registry


def test_existing_packaged_menu_can_be_removed_from_settings(registry, tmp_path):
    executable = tmp_path / "Previous Formatlas.exe"
    executable.touch()
    assert explorer_menu.explorer_menu_enabled() is False

    explorer_menu.set_explorer_menu(executable)
    assert registry.command(VIDEO_VERB) == f'"{executable}" --explorer-convert "%1"'
    assert registry.command(IMAGE_VERB) == f'"{executable}" --explorer-recipe "%1"'
    assert registry.command(FOLDER_VERB) == f'"{executable}" --explorer-recipe "%1"'
    assert registry.keys[VIDEO_VERB]["Icon"] == f'"{executable}",0'
    assert explorer_menu.explorer_menu_enabled() is True

    explorer_menu.set_current_explorer_menu(False)
    assert explorer_menu.explorer_menu_enabled() is False
    assert set(registry.keys) == {UNRELATED_VERB}
    assert registry.notifications == [0x08000000, 0x08000000]


@pytest.mark.parametrize("frozen", [False, True])
def test_enabled_menu_launches_current_app(registry, monkeypatch, tmp_path, frozen):
    install_dir = tmp_path / "Current installation"
    install_dir.mkdir()
    executable = install_dir / ("Formatlas.exe" if frozen else "python.exe")
    executable.touch()
    pythonw = install_dir / "pythonw.exe"
    pythonw.touch()
    monkeypatch.setattr(sys, "executable", str(executable))
    monkeypatch.setattr(sys, "frozen", frozen, raising=False)

    explorer_menu.set_current_explorer_menu(True)

    launch_script = Path(__file__).resolve().parents[1] / "launch.py"
    command = f'"{executable}"' if frozen else f'"{pythonw}" "{launch_script}"'
    assert registry.command(VIDEO_VERB) == f'{command} --explorer-convert "%1"'
    assert registry.command(FOLDER_VERB) == f'{command} --explorer-recipe "%1"'


def test_enabled_menu_launches_installed_python_module_without_source_tree(registry, monkeypatch, tmp_path):
    executable = tmp_path / "python.exe"
    executable.touch()
    monkeypatch.setattr(sys, "executable", str(executable))
    monkeypatch.setattr(sys, "frozen", False, raising=False)
    monkeypatch.setattr(explorer_menu, "__file__", str(tmp_path / "formatlas" / "explorer_menu.py"))

    explorer_menu.set_current_explorer_menu(True)

    assert registry.command(FOLDER_VERB) == f'"{executable}" -m formatlas --explorer-recipe "%1"'


def test_partial_registration_can_be_retried_or_disabled(registry, monkeypatch, tmp_path):
    executable = tmp_path / "Formatlas.exe"
    executable.touch()
    monkeypatch.setattr(sys, "executable", str(executable))
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    registry.failed_writes.add(IMAGE_VERB + r"\command")

    with pytest.raises(PermissionError):
        explorer_menu.set_current_explorer_menu(True)
    assert explorer_menu.explorer_menu_enabled() is True
    assert VIDEO_VERB in registry.keys
    assert registry.notifications == [0x08000000]

    registry.failed_writes.clear()
    explorer_menu.set_current_explorer_menu(True)
    assert registry.command(IMAGE_VERB) == f'"{executable}" --explorer-recipe "%1"'

    registry.blocked.add(IMAGE_VERB + r"\command")
    with pytest.raises(PermissionError):
        explorer_menu.set_current_explorer_menu(False)
    assert explorer_menu.explorer_menu_enabled() is True
    assert VIDEO_VERB not in registry.keys
    assert FOLDER_VERB not in registry.keys

    registry.blocked.clear()
    explorer_menu.set_current_explorer_menu(False)
    assert explorer_menu.explorer_menu_enabled() is False
    assert set(registry.keys) == {UNRELATED_VERB}
