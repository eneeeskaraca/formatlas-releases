"""Local CAJ-family document export using the bundled caj2pdf CLI."""

from __future__ import annotations

import subprocess
from pathlib import Path
from time import monotonic
from typing import Callable

import pikepdf

from .i18n import tr


CAJ_EXTENSIONS = frozenset({".caj", ".kdh", ".nh", ".hn", ".c8"})


class CajError(Exception):
    """A CAJ document could not be converted to PDF."""


class CajCancelled(CajError):
    """The user stopped the conversion."""


def _caj_engine() -> Path:
    package = Path(__file__).resolve().parent
    for path in (
        package / "tools/caj2pdf/caj2pdf.exe",
        package.parent / ".tmp/caj2pdf/bin/caj2pdf.exe",
    ):
        if path.is_file():
            return path
    raise CajError(tr("CAJ dönüştürücüsü bulunamadı. Formatlas’ın Windows paketini açın."))


def export_caj(source: Path, output: Path, *, cancelled: Callable[[], bool]) -> None:
    if cancelled():
        raise CajCancelled(tr("CAJ dönüşümü durduruldu."))
    command = [str(_caj_engine()), "--quiet", str(source), "-o", str(output)]
    deadline = monotonic() + 600
    try:
        with subprocess.Popen(
            command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ) as process:
            try:
                while True:
                    try:
                        _, errors = process.communicate(timeout=0.2)
                        break
                    except subprocess.TimeoutExpired:
                        if cancelled():
                            raise CajCancelled(tr("CAJ dönüşümü durduruldu."))
                        if monotonic() > deadline:
                            raise CajError(tr("CAJ dönüşümü zamanında tamamlanamadı."))
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()
    except OSError as error:
        raise CajError(tr("CAJ dönüştürücüsü çalıştırılamadı. {error}", error=error)) from error

    if process.returncode or not output.is_file():
        detail = errors.decode("utf-8", errors="replace").strip()[-500:]
        message = tr("Bu CAJ belgesi PDF’ye dönüştürülemedi.")
        raise CajError(f"{message}\n{detail}" if detail else message)
    try:
        with pikepdf.Pdf.open(output) as document:
            if not document.pages:
                raise CajError(tr("CAJ belgesinde aktarılabilir sayfa bulunamadı."))
    except pikepdf.PasswordError:
        # A valid PDF carried inside a CAJ file can retain its opening password.
        pass
    except pikepdf.PdfError as error:
        raise CajError(tr("Oluşturulan PDF açılamadı.")) from error
