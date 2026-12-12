"""PyInstaller masaüstü giriş noktası."""

import os
import subprocess
import sys
from pathlib import Path

from formatlas.explorer_menu import DISABLE_FLAG, ENABLE_FLAG, set_explorer_menu
from formatlas.svg import TRACE_WORKER_FLAG, trace_worker
from formatlas.updates import prepared_update


def _set_local_tool_paths(settings):
    tools = Path(settings.value("tools/directory", "", type=str))
    if not tools.is_absolute():
        return
    calibre = tools / "Calibre Portable" / "Calibre"
    demucs = tools / "Formatlas-Demucs"
    fluidsynth = tools / "Formatlas-FluidSynth/fluidsynth-v2.6.3-win10-x64-cpp11/bin"
    if (calibre / "ebook-convert.exe").is_file():
        os.environ.setdefault("FORMATLAS_CALIBRE_DIR", str(calibre))
    if (demucs / "Scripts" / "python.exe").is_file():
        os.environ.setdefault("FORMATLAS_DEMUCS_DIR", str(demucs))
    if (fluidsynth / "fluidsynth.exe").is_file():
        os.environ.setdefault("FORMATLAS_FLUIDSYNTH_DIR", str(fluidsynth))


def _launch_prepared_update() -> bool:
    executable = prepared_update()
    if executable is None:
        return False
    try:
        subprocess.Popen([str(executable), *sys.argv[1:]], env={**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"})
    except OSError:
        return False
    return True


def main() -> int:
    if len(sys.argv) == 5 and sys.argv[1] == TRACE_WORKER_FLAG:
        return trace_worker(*sys.argv[2:])
    if len(sys.argv) == 2 and sys.argv[1] in (ENABLE_FLAG, DISABLE_FLAG):
        if not getattr(sys, "frozen", False) or sys.platform != "win32":
            return 2
        try:
            if sys.argv[1] == ENABLE_FLAG:
                from PySide6.QtCore import QSettings
                from formatlas.i18n import apply_language

                apply_language(QSettings("Formatlas", "Formatlas"))
            set_explorer_menu(Path(sys.executable) if sys.argv[1] == ENABLE_FLAG else None)
        except OSError:
            return 1
        return 0

    if getattr(sys, "frozen", False) and sys.platform == "win32":
        if _launch_prepared_update():
            return 0
        from PySide6.QtCore import QSettings

        _set_local_tool_paths(QSettings("Formatlas", "Formatlas"))

    from formatlas.app import main as run_app

    return run_app()


if __name__ == "__main__":
    raise SystemExit(main())

