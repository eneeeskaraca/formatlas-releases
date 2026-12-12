"""Plan and apply local file name changes without replacing existing files."""

from __future__ import annotations

import ntpath
import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path
from tempfile import mkdtemp

from .i18n import tr


_INVALID_CHARACTERS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED_NAME = re.compile(r'(?:CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[1-9¹²³])', re.IGNORECASE)


class RenameError(Exception):
    """The proposed names are invalid or a file could not be moved."""


@dataclass(frozen=True)
class RenameOptions:
    base: str = ""
    find: str = ""
    replace: str = ""
    prefix: str = ""
    suffix: str = ""
    case: str = "keep"
    start: int | None = None
    digits: int = 3
    extension: str | None = None

    def name_for(self, source: Path, index: int) -> str:
        stem = self.base or source.stem
        if self.find:
            stem = stem.replace(self.find, self.replace)
        if self.case == "lower":
            stem = stem.lower()
        elif self.case == "upper":
            stem = stem.upper()
        stem = f"{self.prefix}{stem}{self.suffix}"
        if self.start is not None:
            number = f"{self.start + index:0{self.digits}d}"
            stem = f"{stem}-{number}" if stem else number
        extension = source.suffix
        if self.extension is not None:
            extension = f".{self.extension.removeprefix('.')}" if self.extension else ""
        return stem + extension if stem else ""


@dataclass(frozen=True)
class RenameChange:
    source: Path
    name: str
    identity: tuple[int, int, int] | None

    @property
    def target(self) -> Path:
        return self.source.parent / self.name

    @property
    def changed(self) -> bool:
        return self.source.name != self.name

    def reverse(self) -> RenameChange:
        return RenameChange(self.target, self.source.name, self.identity)


def _identity(path: Path) -> tuple[int, int, int] | None:
    try:
        details = path.lstat()
    except OSError:
        return None
    if not stat.S_ISREG(details.st_mode):
        return None
    # Windows can inherit a creation timestamp from a recently vacated target name.
    stamp = 0 if details.st_ino else details.st_mtime_ns
    return details.st_dev, details.st_ino, stamp


def plan_rename(paths: list[Path], options: RenameOptions) -> list[RenameChange]:
    roots: dict[Path, Path] = {}
    result = []
    for index, path in enumerate(paths):
        if path.parent not in roots:
            roots[path.parent] = path.parent.resolve()
        source = roots[path.parent] / path.name
        identity = _identity(source)
        if identity is not None and os.name == "nt":
            actual_name = source.resolve().name
            if ntpath.normcase(actual_name) == ntpath.normcase(source.name):
                source = source.with_name(actual_name)
        result.append(RenameChange(source, options.name_for(source, index), identity))
    return result


def rename_issues(plan: list[RenameChange]) -> list[str]:
    sources: dict[tuple[Path, str], list[RenameChange]] = {}
    targets: dict[tuple[Path, str], int] = {}
    for change in plan:
        root = change.source.parent
        sources.setdefault((root, ntpath.normcase(change.source.name)), []).append(change)
        key = root, ntpath.normcase(change.name)
        targets[key] = targets.get(key, 0) + 1

    contents: dict[Path, dict[str, list[str]]] = {}
    issues = []
    for change in plan:
        name = change.name
        root = change.source.parent
        key = root, ntpath.normcase(name)
        owners = sources.get(key, [])
        if change.identity is None or _identity(change.source) != change.identity:
            issues.append(tr("Kaynak dosya bulunamadı veya değiştirildi."))
        elif len(sources[root, ntpath.normcase(change.source.name)]) > 1:
            issues.append(tr("Kaynak dosya listede birden fazla kez yer alıyor."))
        elif (not name or name.endswith((".", " ")) or _INVALID_CHARACTERS.search(name)
              or _RESERVED_NAME.fullmatch(name.partition(".")[0].rstrip(" "))
              or len(name.encode("utf-16-le", errors="surrogatepass")) > 510):
            issues.append(tr("Windows için geçersiz dosya adı."))
        elif targets[key] > 1:
            issues.append(tr("Birden fazla dosya aynı adı alıyor."))
        else:
            if root not in contents:
                names: dict[str, list[str]] = {}
                for entry in root.iterdir():
                    names.setdefault(ntpath.normcase(entry.name), []).append(entry.name)
                contents[root] = names
            allowed = {item.source.name for item in owners if item.changed or item.source == change.source}
            existing = contents[root].get(key[1], [])
            issues.append(tr("Bu ad klasörde zaten kullanılıyor.") if any(item not in allowed for item in existing) else "")
    return issues


def _move(source: Path, target: Path) -> None:
    if os.name == "nt":
        source.rename(target)
        return
    os.link(source, target, follow_symlinks=False)
    try:
        source.unlink()
    except OSError:
        target.unlink()
        raise


def apply_rename(plan: list[RenameChange]) -> list[RenameChange]:
    """Return the undo plan after both rename passes have succeeded."""
    for change, issue in zip(plan, rename_issues(plan)):
        if issue:
            raise RenameError(f"{change.source.name} · {issue}")

    staging: dict[Path, Path] = {}
    moved: list[tuple[RenameChange, Path]] = []
    published: list[tuple[RenameChange, Path]] = []
    try:
        for change in plan:
            if not change.changed:
                continue
            root = change.source.parent
            if root not in staging:
                staging[root] = Path(mkdtemp(prefix=".formatlas-rename-", dir=root))
            staged = staging[root] / change.source.name
            if _identity(change.source) != change.identity:
                raise RenameError(tr("{name} değiştirildi.", name=change.source.name))
            _move(change.source, staged)
            moved.append((change, staged))
        for change, staged in moved:
            _move(staged, change.target)
            published.append((change, staged))
    except (OSError, RenameError) as error:
        failures = []
        for change, staged in reversed(published):
            try:
                if _identity(change.target) != change.identity:
                    raise RenameError(tr("Dosya değiştirildi."))
                _move(change.target, staged)
            except (OSError, RenameError):
                failures.append(str(change.target))
        for change, staged in reversed(moved):
            if staged.exists():
                try:
                    if _identity(staged) != change.identity:
                        raise RenameError(tr("Dosya değiştirildi."))
                    _move(staged, change.source)
                except (OSError, RenameError):
                    failures.append(str(staged))
        if failures:
            raise RenameError(tr("Bazı dosyalar eski konumlarına alınamadı. Dosyaların konumları:\n{paths}", paths="\n".join(failures))) from error
        raise RenameError(tr("Adlandırma tamamlanamadı. Yapılan değişiklikler geri alındı.\n{error}", error=error)) from error
    finally:
        for folder in staging.values():
            try:
                folder.rmdir()
            except OSError:
                pass
    return [change.reverse() for change, _ in moved]
