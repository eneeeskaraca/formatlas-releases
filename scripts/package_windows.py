"""Verify the portable EXE and optionally generate the legacy updater's ZIP."""

import hashlib
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from PyInstaller.archive.readers import CArchiveReader


def verify_package(executable: Path, ffmpeg: Path, caj: Path) -> bytes:
    archive = CArchiveReader(str(executable))
    files = {
        **{f"ffmpeg/{name}": ffmpeg / name for name in (
            "bin/ffmpeg.exe", "bin/ffprobe.exe", "bin/ffplay.exe", "LICENSE", "README.txt",
        )},
        "caj2pdf/caj2pdf.exe": caj / "caj2pdf.exe",
    }
    for name, original in files.items():
        with original.open("rb") as source:
            expected = hashlib.file_digest(source, "sha256").digest()
        packaged = archive.extract(str(Path("formatlas/tools") / name))
        if hashlib.sha256(packaged).digest() != expected:
            raise ValueError(f"Embedded file mismatch: {name}")
        del packaged
    return archive.extract("base_library.zip")


def package(executable: Path, ffmpeg: Path, caj: Path, target: Path, update: Path | None = None):
    library = verify_package(executable, ffmpeg, caj)
    if update is None:
        executable.replace(target)
        return

    with TemporaryDirectory(dir=update.parent) as temporary:
        staged = Path(temporary) / update.name
        with ZipFile(staged, "x") as archive:
            archive.write(executable, "Formatlas/Formatlas.exe")
            # 0.46.0 and 0.46.1 require this exact entry before accepting an update.
            # The standalone EXE always uses its own embedded copy.
            archive.writestr("Formatlas/_internal/base_library.zip", library)
        executable.replace(target)
        staged.replace(update)


if __name__ == "__main__":
    package(*map(Path, sys.argv[1:]))
