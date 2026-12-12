"""Run the locally installed music separation engine in a cancellable process."""

import os
import re
import sys
from pathlib import Path
from typing import Callable

from .i18n import tr
from .local_tools import ToolCancelled, ToolError, run_local_tool


SEPARATION_FORMATS = ("wav", "flac")
MODEL_FILENAME = "955717e8-8726e21a.th"
MODEL_SHA256 = "8726e21a993978c7ba086d3872e7608d7d5bfca646ca4aca459ffda844faa8b4"
_PERCENT = re.compile(r"^\s*([0-9]{1,3})%\|")


def separation_engine() -> tuple[Path, Path]:
    package = Path(__file__).resolve().parent
    nearby = Path(sys.executable).resolve().parent
    configured = os.environ.get("FORMATLAS_DEMUCS_DIR")
    folders = [Path(configured).expanduser()] if configured else [package.parent / ".tools/Formatlas-Demucs", nearby / "Formatlas-Demucs"]
    for folder in folders:
        python = folder / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        model = folder / "models" / MODEL_FILENAME
        if python.is_file() and model.is_file():
            return python.resolve(), model.resolve()
    raise ToolError(tr("Vokal ayırma bileşeni bulunamadı. Kurulum için README’deki Vokal ve müzik bölümüne bakın."))


def separate_sources(
    source: Path, target: Path, engine: tuple[Path, Path], fmt: str, four: bool,
    progress: Callable[[float], None], cancelled: Callable[[], bool],
) -> None:
    python, model = engine
    script = Path(__file__).resolve().parent / "assets/demucs_worker.py"
    command = [str(python), "-I", "-u", str(script), str(source), str(target), str(model), MODEL_SHA256, fmt]
    if four:
        command.append("--four")
    workers = str(min(4, os.cpu_count() or 1))
    environment = dict(os.environ, OMP_NUM_THREADS=workers, MKL_NUM_THREADS=workers)
    last = 0.0

    def report(line: str) -> None:
        nonlocal last
        if match := _PERCENT.match(line):
            last = max(last, min(0.96, int(match[1]) / 100))
            progress(last)

    try:
        run_local_tool(command, target.parent / "ayirma.log", env=environment, cancelled=cancelled, on_line=report)
    except ToolCancelled:
        raise
    except ToolError as error:
        raise ToolError(tr("Vokal ve müzik ayrılamadı. {error}", error=error)) from error
    expected = ("vokal", "davul", "bas", "diger") if four else ("vokal", "eslik")
    if any(not (file := target / f"{name}.{fmt}").is_file() or file.stat().st_size < 32 for name in expected):
        raise ToolError(tr("Ayırma bileşeni tüm ses parçalarını oluşturamadı."))
    progress(1)
