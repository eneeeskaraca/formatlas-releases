"""Register Formatlas to start when the current Windows user signs in."""

import sys
from pathlib import Path
from subprocess import list2cmdline

from .i18n import tr

START_MINIMIZED_SETTING = "startup/minimized"
START_WORKSPACE_SETTING = "startup/workspace"
LAST_WORKSPACE_SETTING = "startup/lastWorkspace"
_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
_RUN_VALUE = "Formatlas"


def _startup_command() -> str:
    executable = Path(sys.executable).absolute()
    if getattr(sys, "frozen", False):
        return list2cmdline([str(executable)])

    pythonw = executable.with_name("pythonw.exe")
    python = str(pythonw if pythonw.is_file() else executable)
    script = Path(__file__).resolve().parents[1] / "launch.py"
    return list2cmdline([python, str(script)] if script.is_file() else [python, "-m", "formatlas"])


def windows_startup_enabled() -> bool:
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY) as key:
            command, _ = winreg.QueryValueEx(key, _RUN_VALUE)
    except FileNotFoundError:
        return False
    return bool(command)


def set_windows_startup(enabled: bool) -> None:
    import winreg

    if enabled:
        command = _startup_command()
        if len(command.encode("utf-16-le")) > 520:
            raise OSError(tr("Formatlas'ın dosya yolu Windows başlangıcı için çok uzun."))
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, _RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, _RUN_VALUE, 0, winreg.REG_SZ, command)
    else:
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
                winreg.DeleteValue(key, _RUN_VALUE)
        except FileNotFoundError:
            pass
