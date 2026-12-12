"""Extract and create archives without replacing existing files."""

from __future__ import annotations

import ntpath
import os
import re
import stat
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .converter import _publish, _publish_directory
from .i18n import tr

ARCHIVE_EXTENSIONS = frozenset({".zip", ".rar", ".7z"})
ARCHIVE_WRITE_FORMATS = {"zip": "zip", "7z": "7zip"}
_WINDOWS_DEVICE = re.compile(r"^(?:CON|PRN|AUX|NUL|COM[0-9¹²³]|LPT[0-9¹²³])(?:\.|$)", re.IGNORECASE)
_UNSAFE_CHARS = re.compile(r'[<>:"|?*\x00-\x1f]')


class ExtractionError(Exception):
    """An archive could not be opened or extracted."""


class ExtractionCancelled(ExtractionError):
    """The user stopped extraction."""


class ArchiveCreationError(Exception):
    """The selected files could not be written to an archive."""


class ArchiveCreationCancelled(ArchiveCreationError):
    """The user stopped archive creation."""


@dataclass(frozen=True)
class ExtractionResult:
    destination: Path
    file_count: int


def archive_backend():
    # Windows uses this system libarchive build for its own tar utility.
    if os.name == "nt" and "LIBARCHIVE" not in os.environ:
        system_library = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "archiveint.dll"
        if system_library.is_file():
            os.environ["LIBARCHIVE"] = str(system_library)
    try:
        import libarchive
        from libarchive.exception import ArchiveError
    except (ImportError, OSError, TypeError, AttributeError) as error:
        raise ExtractionError(tr("Arşiv motoru yüklenemedi. Sistem libarchive bileşenini kontrol edin.")) from error
    return libarchive, ArchiveError


def _member_path(name: str | bytes | None) -> tuple[str, ...]:
    if name is None:
        raise ExtractionError(tr("Arşivde okunamayan bir dosya adı var."))
    if isinstance(name, bytes):
        try:
            name = name.decode("utf-8")
        except UnicodeError as error:
            raise ExtractionError(tr("Arşivde okunamayan bir dosya adı var.")) from error
    normalized = name.replace("\\", "/")
    if normalized.startswith("/"):
        raise ExtractionError(tr("Arşivde mutlak yol var: {name}", name=name))
    parts = tuple(part for part in normalized.split("/") if part not in ("", "."))
    if any(
        part == ".." or _UNSAFE_CHARS.search(part) or part.endswith((".", " "))
        or _WINDOWS_DEVICE.match(part)
        for part in parts
    ):
        raise ExtractionError(tr("Arşivde geçersiz dosya yolu var: {name}", name=name))
    return parts


def extract_archive(
    source: Path, output_dir: Path | None = None, passphrase: str | None = None,
    *, cancelled: Callable[[], bool] = lambda: False,
) -> ExtractionResult:
    source = source.expanduser().resolve()
    if source.suffix.lower() not in ARCHIVE_EXTENSIONS or not source.is_file():
        raise ExtractionError(tr("Var olan bir ZIP, RAR veya 7z dosyası seçin."))
    libarchive, BackendError = archive_backend()
    root = output_dir.expanduser().resolve() if output_dir else source.parent / "Formatlas"
    root.mkdir(parents=True, exist_ok=True)
    count = 0
    with tempfile.TemporaryDirectory(dir=root, prefix=".formatlas-archive-") as temporary:
        staged = Path(temporary) / "content"
        staged.mkdir()
        try:
            with libarchive.file_reader(str(source), filter_name="none", passphrase=passphrase) as entries:
                for entry in entries:
                    if cancelled():
                        raise ExtractionCancelled(tr("Arşiv açma işlemi durduruldu."))
                    parts = _member_path(entry.pathname)
                    if entry.islnk or entry.issym or not (entry.isfile or entry.isdir):
                        raise ExtractionError(tr("Arşivde desteklenmeyen bir bağlantı veya özel dosya var: {name}", name=entry.pathname))
                    if entry.isdir:
                        staged.joinpath(*parts).mkdir(exist_ok=True, parents=True)
                        continue
                    if not parts:
                        raise ExtractionError(tr("Arşivde adı boş bir dosya var."))
                    destination = staged.joinpath(*parts)
                    destination.parent.mkdir(exist_ok=True, parents=True)
                    written = 0
                    with destination.open("xb") as output:
                        for block in entry.get_blocks(block_size=256 * 1024):
                            if cancelled():
                                raise ExtractionCancelled(tr("Arşiv açma işlemi durduruldu."))
                            output.write(block)
                            written += len(block)
                    if entry.size is not None and written != entry.size:
                        raise ExtractionError(tr("{name} eksik açıldı.", name=entry.pathname))
                    count += 1
        except BackendError as error:
            raise ExtractionError(tr("{name} açılamadı. {error}", name=source.name, error=error.msg)) from error
        except FileExistsError as error:
            raise ExtractionError(tr("Arşivde aynı yola yazan birden fazla dosya var.")) from error
        if cancelled():
            raise ExtractionCancelled(tr("Arşiv açma işlemi durduruldu."))
        archive_stem = source.stem.rstrip(" .") or tr("Arşiv")
        return ExtractionResult(_publish_directory(staged, root, archive_stem), count)


def _creation_entries(paths: list[Path], excluded: set[Path], cancelled):
    pending = [(path, path.name) for path in reversed(paths)]
    names = set()
    while pending:
        if cancelled():
            raise ArchiveCreationCancelled(tr("Arşiv oluşturma durduruldu."))
        path, name = pending.pop()
        if path in excluded:
            continue
        info = path.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_reparse_tag", 0) == stat.IO_REPARSE_TAG_MOUNT_POINT:
            raise ArchiveCreationError(tr("Arşiv için doğrudan bir dosya veya klasör seçin. Bağlantı: {name}", name=path.name))
        if not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode)):
            raise ArchiveCreationError(tr("Bu dosya arşive eklenemiyor: {name}", name=path.name))
        if not name or "/".join(_member_path(name)) != name:
            raise ArchiveCreationError(tr("Arşiv için geçersiz dosya adı: {name}", name=name))
        key = ntpath.normcase(name)
        if key in names:
            raise ArchiveCreationError(tr("Arşivde birden fazla öğe aynı adı kullanıyor: {name}", name=name))
        names.add(key)
        yield path, name, info
        if stat.S_ISDIR(info.st_mode):
            children = sorted(path.iterdir(), key=lambda child: child.name.casefold(), reverse=True)
            pending.extend((child, f"{name}/{child.name}") for child in children)


def _read_archive_source(path: Path, expected: os.stat_result, cancelled):
    with path.open("rb") as stream:
        info = os.fstat(stream.fileno())
        if (info.st_dev, info.st_ino, info.st_size) != (expected.st_dev, expected.st_ino, expected.st_size):
            raise ArchiveCreationError(tr("Arşivleme sırasında dosya değişti: {name}", name=path.name))
        remaining = info.st_size
        while remaining:
            if cancelled():
                raise ArchiveCreationCancelled(tr("Arşiv oluşturma durduruldu."))
            data = stream.read(min(remaining, 256 * 1024))
            if not data:
                raise ArchiveCreationError(tr("Dosya tam olarak okunamadı: {name}", name=path.name))
            remaining -= len(data)
            yield data
        after = os.fstat(stream.fileno())
        if (after.st_size, after.st_mtime_ns) != (expected.st_size, expected.st_mtime_ns):
            raise ArchiveCreationError(tr("Arşivleme sırasında dosya değişti: {name}", name=path.name))


def create_archive(
    paths: list[Path], output_dir: Path | None, output_format: str, name: str = "",
    *, cancelled: Callable[[], bool] = lambda: False,
) -> Path:
    if output_format not in ARCHIVE_WRITE_FORMATS:
        raise ArchiveCreationError(tr("ZIP veya 7z çıktı biçimini seçin."))
    expanded = [path.expanduser().absolute() for path in paths]
    sources = list(dict.fromkeys(path.parent.resolve() / path.name for path in expanded))
    if not sources:
        raise ArchiveCreationError(tr("Arşive eklemek için dosya veya klasör seçin."))
    root = (output_dir or (sources[0].parent / "Formatlas")).expanduser().resolve()
    extension = f".{output_format}"
    stem = name.strip()
    if stem.lower().endswith(extension):
        stem = stem[:-len(extension)]
    if not stem:
        source = sources[0]
        stem = (source.name if source.is_dir() else source.stem) if len(sources) == 1 else tr("Arşiv")
    try:
        if _member_path(stem) != (stem,):
            raise ArchiveCreationError(tr("Klasör yolu içermeyen bir arşiv adı girin."))
        libarchive, BackendError = archive_backend()
    except ExtractionError as error:
        raise ArchiveCreationError(str(error)) from error
    from libarchive.entry import FileType

    excluded = set()
    for folder in (root, *root.parents):
        if folder.exists():
            break
        excluded.add(folder)
    root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root, prefix=".formatlas-archive-") as temporary:
        workspace = Path(temporary)
        excluded.add(workspace)
        output = workspace / f"archive{extension}"
        options = "hdrcharset=UTF-8" if output_format == "zip" else ""
        try:
            with output.open("wb") as stream, libarchive.fd_writer(
                stream.fileno(), ARCHIVE_WRITE_FORMATS[output_format], options=options,
            ) as archive:
                for source, member, info in _creation_entries(sources, excluded, cancelled):
                    if stat.S_ISDIR(info.st_mode):
                        archive.add_file_from_memory(member, 0, b"", filetype=FileType.DIRECTORY, permission=0o755, mtime=info.st_mtime)
                    else:
                        archive.add_file_from_memory(
                            member, info.st_size, _read_archive_source(source, info, cancelled), mtime=info.st_mtime,
                        )
        except (ExtractionError, BackendError) as error:
            raise ArchiveCreationError(tr("Arşiv oluşturulamadı. {error}", error=error)) from error
        if cancelled():
            raise ArchiveCreationCancelled(tr("Arşiv oluşturma durduruldu."))
        return _publish(output, root, stem, extension)
