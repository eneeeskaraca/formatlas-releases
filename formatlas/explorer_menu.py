"""Per-user File Explorer actions for converted media and image recipes."""

import sys
from pathlib import Path

from .converter import SUPPORTED_EXTENSIONS
from .i18n import N_, tr
from .media_encoding import VIDEO_INPUTS

CONVERT_FLAG = "--explorer-convert"
RECIPE_FLAG = "--explorer-recipe"
ENABLE_FLAG = "--explorer-menu-enable"
DISABLE_FLAG = "--explorer-menu-disable"

MENU_LABEL = N_("Formatlas ile çevir")
VERB = "Formatlas.Convert"
RECIPE_LABEL = N_("Formatlas tarifini uygula")
RECIPE_VERB = "Formatlas.Recipe"
_ASSOCIATIONS = r"Software\Classes\SystemFileAssociations"
_EXTENSIONS = sorted(VIDEO_INPUTS - {"gif"})


def _menu_entries():
    menu_label = tr(MENU_LABEL)
    recipe_label = tr(RECIPE_LABEL)
    for extension in _EXTENSIONS:
        yield rf"{_ASSOCIATIONS}\.{extension}\shell\{VERB}", menu_label, CONVERT_FLAG
    for extension in sorted(SUPPORTED_EXTENSIONS):
        yield rf"{_ASSOCIATIONS}\{extension}\shell\{RECIPE_VERB}", recipe_label, RECIPE_FLAG
    yield rf"Software\Classes\Directory\shell\{RECIPE_VERB}", recipe_label, RECIPE_FLAG


def explorer_menu_enabled() -> bool:
    """Detect any registered Formatlas verb, including incomplete registrations."""
    if sys.platform != "win32":
        return False

    import winreg

    first_error = None
    for key_path, _, _ in _menu_entries():
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_QUERY_VALUE):
                return True
        except FileNotFoundError:
            pass
        except OSError as error:
            if first_error is None:
                first_error = error
    if first_error is not None:
        raise first_error
    return False


def set_current_explorer_menu(enabled: bool) -> None:
    """Register this running copy of Formatlas, or remove its Explorer verbs."""
    if sys.platform != "win32":
        raise OSError(tr("Dosya Gezgini menüsü yalnızca Windows'ta kullanılabilir."))

    if not enabled:
        set_explorer_menu(None)
        return

    executable = Path(sys.executable).absolute()
    if getattr(sys, "frozen", False):
        set_explorer_menu(executable)
        return

    pythonw = executable.with_name("pythonw.exe")
    interpreter = pythonw if pythonw.is_file() else executable
    source_root = Path(__file__).resolve().parent
    script = source_root.parent / "launch.py"
    entry_point = f'"{script}"' if script.is_file() else "-m formatlas"
    icon = source_root / "assets" / "formatlas.ico"
    _set_explorer_menu((f'"{interpreter}" {entry_point}', icon if icon.is_file() else interpreter))


def set_explorer_menu(executable: Path | None) -> None:
    """Register the packaged executable, or remove the Formatlas verbs."""
    if executable is None:
        _set_explorer_menu(None)
        return

    executable = executable.resolve(strict=True)
    if not executable.is_file():
        raise FileNotFoundError(executable)
    _set_explorer_menu((f'"{executable}"', executable))


def _set_explorer_menu(target: tuple[str, Path] | None) -> None:
    import ctypes
    import winreg

    first_error = None
    for key_path, label, flag in _menu_entries():
        command_path = key_path + r"\command"
        try:
            if target is None:
                for path in (command_path, key_path):
                    try:
                        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, path)
                    except FileNotFoundError:
                        pass
                continue

            command, icon = target
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key_path) as verb:
                winreg.SetValueEx(verb, None, 0, winreg.REG_SZ, label)
                winreg.SetValueEx(verb, "Icon", 0, winreg.REG_SZ, f'"{icon}",0')
                winreg.SetValueEx(verb, "MultiSelectModel", 0, winreg.REG_SZ, "Single")
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, command_path) as action:
                winreg.SetValueEx(action, None, 0, winreg.REG_SZ, f'{command} {flag} "%1"')
        except OSError as error:
            if first_error is None:
                first_error = error

    # SHCNE_ASSOCCHANGED refreshes Explorer's association cache.
    ctypes.windll.shell32.SHChangeNotify(0x08000000, 0, None, None)
    if first_error is not None:
        raise first_error
