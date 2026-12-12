"""Convert local e-books using the installed or portable Calibre engine."""

from __future__ import annotations

import os
import re
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .i18n import N_, tr
from .local_tools import ToolCancelled, ToolError, run_local_tool


EBOOK_INPUTS = frozenset(".azw .azw3 .azw4 .cbz .cbr .cb7 .cbc .chm .djvu .docx .epub .fb2 .fbz .htm .html .htmlz .kepub .lit .lrf .mobi .odt .pdf .prc .pdb .pml .rb .rtf .snb .tcr .txt .txtz".split())
EBOOK_FORMATS = {
    "epub": "EPUB", "mobi": "MOBI", "azw": N_("AZW (eski Kindle)"), "azw3": "AZW3 (Kindle)", "kepub": "KEPUB (Kobo)",
    "pdf": "PDF", "docx": "DOCX", "fb2": "FB2", "txt": "TXT", "rtf": "RTF",
}
_PERCENT = re.compile(r"^([0-9]{1,3})%")


class EbookError(Exception):
    """A book conversion failed."""


class EbookCancelled(EbookError):
    """The user cancelled book conversion."""


@dataclass(frozen=True)
class EbookOptions:
    format: str = "epub"
    engine_dir: Path | None = None

    def __post_init__(self):
        if self.format not in EBOOK_FORMATS:
            raise EbookError(tr("Geçerli bir e-kitap çıktı biçimi seçin."))


def ebook_engine(preferred: Path | None = None) -> Path:
    filename = "ebook-convert.exe" if os.name == "nt" else "ebook-convert"
    if preferred is None and (configured := os.environ.get("FORMATLAS_CALIBRE_DIR")):
        preferred = Path(configured)
    if preferred is not None:
        root = preferred.expanduser()
        for folder in (root, root / "Calibre", root / "Calibre Portable/Calibre"):
            if (candidate := folder / filename).is_file():
                return candidate.resolve()
        raise EbookError(tr("Seçilen Calibre klasöründe ebook-convert bulunamadı."))

    portable = Path(__file__).resolve().parents[1] / ".tools/Calibre Portable/Calibre"
    nearby = Path(sys.executable).parent / "Calibre Portable/Calibre"
    folders = [portable, nearby]
    if os.name == "nt":
        folders.extend(Path(root) / "Calibre2" for key in ("ProgramFiles", "ProgramFiles(x86)") if (root := os.environ.get(key)))
    for folder in folders:
        if (candidate := folder / filename).is_file():
            return candidate.resolve()
    executable = shutil.which(filename)
    if executable:
        return Path(executable).resolve()
    raise EbookError(tr("Calibre bulunamadı. Calibre’nin kurulu veya taşınabilir klasörünü seçin."))


def write_ebook(
    source: Path, output: Path, options: EbookOptions, *,
    cancelled: Callable[[], bool] = lambda: False, progress: Callable[[float], None] = lambda _: None,
) -> None:
    engine = ebook_engine(options.engine_dir)
    legacy = options.format == "azw"
    rendered = output.with_suffix(".mobi") if legacy else output
    command = [str(engine), str(source), str(rendered)]
    if legacy:
        command.extend(("--mobi-file-type", "old"))
    env = dict(os.environ, CALIBRE_CONFIG_DIRECTORY=str(output.parent / "calibre-config"),
               CALIBRE_TEMP_DIR=str(output.parent), PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1")
    last = 0.0

    def report(line: str) -> None:
        nonlocal last
        if match := _PERCENT.match(line):
            last = max(last, min(0.99, int(match[1]) / 100))
            progress(last)

    try:
        run_local_tool(command, output.parent / "calibre.log", env=env, cancelled=cancelled, on_line=report)
    except ToolCancelled as error:
        raise EbookCancelled(str(error)) from error
    except ToolError as error:
        raise EbookError(tr("E-kitap dönüştürülemedi. {error}", error=error)) from error
    if not rendered.is_file() or not rendered.stat().st_size:
        raise EbookError(tr("Calibre kullanılabilir bir çıktı oluşturmadı."))
    if legacy:
        with rendered.open("rb") as binary:
            binary.seek(60)
            if binary.read(8) != b"BOOKMOBI":
                raise EbookError(tr("Oluşturulan eski Kindle dosyası okunamadı."))
        rendered.rename(output)
