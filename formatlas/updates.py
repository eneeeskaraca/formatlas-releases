"""Check for and stage verified Formatlas releases for the Windows launcher."""

from collections.abc import Callable
from dataclasses import dataclass
import hashlib
from http.client import HTTPException
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import uuid
from tempfile import TemporaryDirectory
from time import monotonic
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from zipfile import BadZipFile, ZIP_DEFLATED, ZIP_STORED, ZipFile, ZipInfo
from zlib import error as ZlibError

from . import __version__
from .i18n import tr
from .project_info import RELEASE_REPOSITORY


_VERSION = re.compile(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)")
_SHA256 = re.compile(r"[a-f0-9]{64}")
_REPOSITORY = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9-]*/[a-zA-Z0-9_.-]+")
_CDN_PATHS = {
    "release-assets.githubusercontent.com": "/github-production-release-asset/",
    "objects.githubusercontent.com": "/github-production-release-asset-2e65be/",
}
_USER_AGENT = f"Formatlas/{__version__}"
_SOCKET_TIMEOUT = 10
_CHECK_TIMEOUT = 20
_DOWNLOAD_TIMEOUT = 20 * 60
_CHUNK_SIZE = 256 * 1024
_MAX_METADATA_BYTES = 1024 * 1024
_MAX_ARCHIVE_BYTES = 2 * 1024**3
_MAX_UNPACKED_BYTES = 6 * 1024**3
_MAX_ARCHIVE_MEMBERS = 50_000
_PUBLICATION_MARKER = ".formatlas-verified"
_WINDOWS_DEVICES = {
    "CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$",
    *(prefix + digit for prefix in ("COM", "LPT") for digit in "123456789¹²³"),
}
_INVALID_WINDOWS_CHARS = frozenset('<>:"\\|?*')


class UpdateError(Exception):
    """A release check or download failed in a way that can be shown to the user."""


@dataclass(frozen=True)
class UpdateRelease:
    version: str
    url: str
    sha256: str
    size: int


def _version_key(version: str) -> tuple[tuple[int, str], ...] | None:
    match = _VERSION.fullmatch(version)
    if match is None:
        return None
    # Canonical numerals sort by digit count first, then by the digits themselves.
    return tuple((len(part), part) for part in match.groups())


def _asset_name(version: str, msi: bool = False) -> str:
    if msi:
        return f"Formatlas-{version}-Setup.msi"
    return f"Formatlas-{version}-windows-x64.zip"


def _repository() -> str:
    if not RELEASE_REPOSITORY or not _REPOSITORY.fullmatch(RELEASE_REPOSITORY):
        raise UpdateError(tr("Formatlas güncelleme adresi tanımlı değil."))
    if RELEASE_REPOSITORY.split("/", 1)[1] in {".", ".."}:
        raise UpdateError(tr("Formatlas güncelleme adresi geçerli değil."))
    return RELEASE_REPOSITORY


def _asset_matches(url: str, repository: str, tag: str, version: str, msi: bool = False) -> bool:
    prefix = "https://github.com/"
    if not url.startswith(prefix):
        return False
    owner_repo, separator, asset = url[len(prefix):].partition("/releases/download/")
    return bool(separator) and owner_repo.lower() == repository.lower() and asset == f"{tag}/{_asset_name(version, msi)}"


class _ApprovedRedirects(HTTPRedirectHandler):
    max_redirections = 3
    max_repeats = 1

    def __init__(self, *, download: bool) -> None:
        self.download = download

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urlsplit(newurl)
        path_prefix = _CDN_PATHS.get(target.netloc)
        if self.download and target.scheme == "https" and path_prefix and target.path.startswith(path_prefix):
            return super().redirect_request(req, fp, code, msg, headers, newurl)
        if fp is not None:
            fp.close()
        raise UpdateError(tr("GitHub beklenmeyen bir güncelleme adresine yönlendirdi."))


def _open_url(request: Request, *, download: bool):
    opener = build_opener(_ApprovedRedirects(download=download))
    return opener.open(request, timeout=_SOCKET_TIMEOUT)


def _release_metadata(repository: str) -> dict:
    request = Request(
        f"https://api.github.com/repos/{repository}/releases/latest",
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": _USER_AGENT,
            "X-GitHub-Api-Version": "2026-03-10",
        },
    )
    deadline = monotonic() + _CHECK_TIMEOUT
    body = bytearray()
    try:
        with _open_url(request, download=False) as response:
            while True:
                chunk = response.read1(_CHUNK_SIZE)
                if monotonic() >= deadline:
                    raise TimeoutError
                if not chunk:
                    break
                body.extend(chunk)
                if len(body) > _MAX_METADATA_BYTES:
                    raise UpdateError(tr("GitHub sürüm bilgisi beklenenden büyük."))
    except HTTPError as exc:
        exc.close()
        if exc.code == 404:
            raise UpdateError(tr("GitHub'da yayımlanmış bir Formatlas sürümü bulunamadı.")) from exc
        raise UpdateError(tr("GitHub sürüm bilgisine ulaşılamadı (HTTP {code}).", code=exc.code)) from exc
    except (OSError, HTTPException, ValueError) as exc:
        raise UpdateError(tr("GitHub sürüm bilgisine ulaşılamadı. İnternet bağlantınızı kontrol edin.")) from exc

    try:
        metadata = json.loads(body)
    except (ValueError, RecursionError) as exc:
        raise UpdateError(tr("GitHub sürüm bilgisi okunamadı.")) from exc
    if not isinstance(metadata, dict):
        raise UpdateError(tr("GitHub sürüm bilgisi okunamadı."))
    return metadata


def managed_version() -> str | None:
    """Recognize the registered executable and its verified legacy ZIP redirect only."""
    if sys.platform != "win32" or not getattr(sys, "frozen", False):
        return None
    import ctypes
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Formatlas\Installation") as key:
            folder = Path(winreg.QueryValueEx(key, "Path")[0])
    except FileNotFoundError:
        return None
    installed = folder / "Formatlas.exe"
    if not folder.is_absolute() or not _is_normal_path(installed):
        return None
    running = Path(sys.executable)
    if running != installed:
        releases = _releases_directory()
        if not releases or _published_executable(releases / __version__) != running:
            return None
    api = ctypes.windll.msi
    product = ctypes.create_unicode_buffer(39)
    version = ctypes.create_unicode_buffer(64)
    for index in range(32):
        if api.MsiEnumRelatedProductsW("{06426A5B-A00E-44D5-A77B-E22AF2B1B27F}", 0, index, product):
            break
        size = ctypes.c_uint(len(version))
        if api.MsiGetProductInfoW(product.value, "VersionString", version, ctypes.byref(size)) == 0:
            if _version_key(version.value) is not None:
                return version.value
    raise UpdateError(tr("Windows kurulum kaydı okunamadı. Güncelleme başlatılmadı."))


def _eligible(version: str, registered: str | None) -> bool:
    target, running = _version_key(version), _version_key(__version__)
    if not target or not running or target < running:
        return False
    if registered is None:
        return target > running
    installed = _version_key(registered)
    return installed is not None and target > installed


def needs_registration_update() -> bool:
    """Finish an update initiated by a ZIP-only client without upgrading a portable install."""
    registered = managed_version()
    return registered is not None and _eligible(__version__, registered)


def hand_off_installer(release: UpdateRelease, package: Path, *, relaunch: bool = False) -> None:
    """Start the independent Windows helper after the main event loop exits."""
    releases = _releases_directory()
    registered = managed_version()
    if (not registered or not releases or not _eligible(release.version, registered)
            or package != releases.parent / _asset_name(release.version, True)
            or not _SHA256.fullmatch(release.sha256) or not _is_normal_path(package)
            or package.stat().st_size != release.size
            or not all(_is_normal_path(d, directory=True) for d in (releases.parent.parent, releases.parent))):
        raise UpdateError(tr("Windows güncelleme paketi doğrulanamadı."))
    source = Path(__file__).resolve().parents[1] / "FormatlasMaintenance.exe"
    helper = package.parent / f"FormatlasUpdate-{uuid.uuid4().hex}.exe"
    with source.open("rb") as src, helper.open("xb") as dest:
        shutil.copyfileobj(src, dest)
    command = [str(helper), "apply", str(os.getpid()), release.version, release.sha256]
    if relaunch:
        command.append("--relaunch")
    subprocess.Popen(command, cwd=package.parent, creationflags=subprocess.CREATE_NO_WINDOW)


def check_for_update() -> UpdateRelease | None:
    """Return a verifiable package for a newer, stable release if one is available."""
    repository = _repository()
    metadata = _release_metadata(repository)
    tag = metadata.get("tag_name")
    if not isinstance(tag, str):
        raise UpdateError(tr("GitHub sürüm etiketi okunamadı."))
    version = tag.removeprefix("v")
    if _version_key(__version__) is None:
        raise UpdateError(tr("Yüklü Formatlas sürümü okunamadı."))
    draft = metadata.get("draft")
    prerelease = metadata.get("prerelease")
    registered = managed_version()
    if not _eligible(version, registered) or draft is True or prerelease is True:
        return None
    assets = metadata.get("assets")
    if not isinstance(assets, list) or draft is not False or prerelease is not False:
        raise UpdateError(tr("GitHub sürüm bilgisi eksik."))
    expected_name = _asset_name(version, registered is not None)
    matching = [asset for asset in assets if isinstance(asset, dict) and asset.get("name") == expected_name]
    if len(matching) != 1 or matching[0].get("state") != "uploaded":
        raise UpdateError(tr("Formatlas {version} için Windows x64 güncelleme paketi bulunamadı.", version=version))

    asset = matching[0]
    url = asset.get("browser_download_url")
    if not isinstance(url, str) or not _asset_matches(url, repository, tag, version, registered is not None):
        raise UpdateError(tr("GitHub güncelleme paketinin adresi geçerli değil."))
    digest = asset.get("digest")
    if not isinstance(digest, str) or not digest.startswith("sha256:") or not _SHA256.fullmatch(digest[7:].lower()):
        raise UpdateError(tr("GitHub güncelleme paketinin SHA-256 doğrulama bilgisi eksik veya geçersiz."))
    size = asset.get("size")
    if type(size) is not int or not 0 < size <= _MAX_ARCHIVE_BYTES:
        raise UpdateError(tr("GitHub güncelleme paketinin boyutu geçersiz."))
    return UpdateRelease(version, url, digest[7:].lower(), size)


def _check_cancelled(cancelled: Callable[[], bool]) -> None:
    if cancelled():
        raise UpdateError(tr("Güncelleme iptal edildi."))


def _download(
    release: UpdateRelease, archive: Path, cancelled: Callable[[], bool], progress: Callable[[int], None] | None,
) -> None:
    request = Request(release.url, headers={"User-Agent": _USER_AGENT})
    deadline = monotonic() + _DOWNLOAD_TIMEOUT
    digest = hashlib.sha256()
    downloaded = 0
    last_percent = 0
    if progress is not None:
        progress(last_percent)
    try:
        with _open_url(request, download=True) as response, archive.open("xb") as output:
            while True:
                _check_cancelled(cancelled)
                chunk = response.read1(_CHUNK_SIZE)
                if monotonic() >= deadline:
                    raise TimeoutError
                if not chunk:
                    break
                downloaded += len(chunk)
                if downloaded > release.size:
                    raise UpdateError(tr("İndirilen güncelleme paketi beklenenden büyük."))
                digest.update(chunk)
                output.write(chunk)
                if progress is not None:
                    percent = min(99, downloaded * 100 // release.size)
                    if percent != last_percent:
                        last_percent = percent
                        progress(percent)
    except HTTPError as exc:
        exc.close()
        raise UpdateError(tr("GitHub güncelleme paketi indirilemedi (HTTP {code}).", code=exc.code)) from exc
    except (OSError, HTTPException, ValueError) as exc:
        raise UpdateError(tr("Güncelleme paketi indirilemedi veya kaydedilemedi.")) from exc

    if downloaded != release.size or digest.hexdigest() != release.sha256:
        raise UpdateError(tr("İndirilen güncelleme paketinin bütünlüğü doğrulanamadı."))
    if progress is not None:
        progress(100)


def _archive_parts(member: ZipInfo) -> tuple[str, ...]:
    name = member.orig_filename
    parts = tuple(name.removesuffix("/").split("/"))
    unix_type = stat.S_IFMT(member.external_attr >> 16)
    expected_type = stat.S_IFDIR if name.endswith("/") else stat.S_IFREG
    if unix_type not in (0, expected_type) or member.external_attr & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise UpdateError(tr("Güncelleme arşivinde desteklenmeyen bir dosya türü var."))
    if parts[0] != "Formatlas":
        raise UpdateError(tr("Güncelleme arşivinin klasör yapısı geçersiz."))
    for part in parts:
        if (
            not part
            or part.endswith((".", " "))
            or part.partition(".")[0].rstrip(" ").upper() in _WINDOWS_DEVICES
            or any(ord(character) < 32 or character in _INVALID_WINDOWS_CHARS for character in part)
        ):
            raise UpdateError(tr("Güncelleme arşivinde geçersiz bir dosya yolu var."))
    return parts


def _extract(archive: Path, destination: Path, cancelled: Callable[[], bool]) -> None:
    try:
        with ZipFile(archive) as package:
            members = package.infolist()
            if len(members) > _MAX_ARCHIVE_MEMBERS or sum(item.file_size for item in members) > _MAX_UNPACKED_BYTES:
                raise UpdateError(tr("Güncelleme arşivi açıldığında izin verilen boyutu aşıyor."))
            paths: dict[tuple[str, ...], tuple[str, ...]] = {}
            entries: set[tuple[str, ...]] = set()
            for member in members:
                _check_cancelled(cancelled)
                parts = _archive_parts(member)
                key = tuple(part.casefold() for part in parts)
                if key in entries:
                    raise UpdateError(tr("Güncelleme arşivinde aynı dosya yolu birden çok kez kullanılmış."))
                entries.add(key)
                for length in range(1, len(key) + 1):
                    if paths.setdefault(key[:length], parts[:length]) != parts[:length]:
                        raise UpdateError(tr("Güncelleme arşivinde çakışan dosya adları var."))

                if member.compress_type not in (ZIP_STORED, ZIP_DEFLATED) or member.flag_bits & 1:
                    raise UpdateError(tr("Güncelleme arşivinin sıkıştırma biçimi desteklenmiyor."))
                target = destination.joinpath(*parts)
                if member.is_dir():
                    if member.file_size:
                        raise UpdateError(tr("Güncelleme arşivi bozuk."))
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                written = 0
                with package.open(member) as source, target.open("xb") as output:
                    while chunk := source.read(_CHUNK_SIZE):
                        _check_cancelled(cancelled)
                        written += len(chunk)
                        if written > member.file_size:
                            raise UpdateError(tr("Güncelleme arşivi bozuk."))
                        output.write(chunk)
                if written != member.file_size:
                    raise UpdateError(tr("Güncelleme arşivi bozuk."))
    except (BadZipFile, EOFError, OSError, RuntimeError, ValueError, ZlibError) as exc:
        raise UpdateError(tr("Güncelleme arşivi açılamadı.")) from exc


def _is_normal_path(path: Path, *, directory: bool = False) -> bool:
    try:
        info = path.lstat()
    except OSError:
        return False
    if getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        return False
    return stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode) and info.st_size > 0


def _package_executable(directory: Path) -> Path | None:
    package = directory / "Formatlas"
    internal = package / "_internal"
    executable = package / "Formatlas.exe"
    if (
        _is_normal_path(directory, directory=True)
        and _is_normal_path(package, directory=True)
        and _is_normal_path(internal, directory=True)
        and _is_normal_path(executable)
        and _is_normal_path(internal / "base_library.zip")
    ):
        return executable
    return None


def _published_executable(directory: Path, *, sha256: str | None = None) -> Path | None:
    executable = _package_executable(directory)
    marker = directory / _PUBLICATION_MARKER
    if not executable or not _is_normal_path(marker):
        return None
    try:
        with marker.open(encoding="ascii") as source:
            lines = source.read(128).splitlines()
    except (OSError, UnicodeError):
        return None
    if len(lines) == 2 and lines[0] == directory.name and _SHA256.fullmatch(lines[1]):
        if sha256 is None or lines[1] == sha256:
            return executable
    return None


def _releases_directory() -> Path | None:
    local_app_data = Path(os.environ.get("LOCALAPPDATA", ""))
    if local_app_data.is_absolute():
        return local_app_data / "Formatlas" / "updates" / "releases"
    return None


def prepare_update(
    release: UpdateRelease, *, cancelled: Callable[[], bool] = lambda: False,
    progress: Callable[[int], None] | None = None,
) -> Path:
    """Stage a verified installer for Windows or an extracted portable update."""
    repository = _repository()
    registered = managed_version()
    if (
        not _eligible(release.version, registered)
        or not _SHA256.fullmatch(release.sha256)
        or type(release.size) is not int
        or not 0 < release.size <= _MAX_ARCHIVE_BYTES
    ):
        raise UpdateError(tr("Seçilen güncelleme paketi geçerli değil."))
    tags = (release.version, f"v{release.version}")
    if not any(_asset_matches(release.url, repository, tag, release.version, registered is not None) for tag in tags):
        raise UpdateError(tr("Seçilen güncelleme paketinin adresi geçerli değil."))
    releases = _releases_directory()
    if releases is None:
        raise UpdateError(tr("Güncellemeler için Windows kullanıcı klasörü bulunamadı."))
    _check_cancelled(cancelled)
    destination = releases / release.version
    try:
        for directory in (releases.parent.parent, releases.parent, releases):
            directory.mkdir(exist_ok=True)
            if not _is_normal_path(directory, directory=True):
                raise UpdateError(tr("Formatlas güncelleme klasörü kullanılamıyor."))
        if registered is not None:
            target = releases.parent / _asset_name(release.version, True)
            with TemporaryDirectory(prefix=".preparing-", dir=releases, ignore_cleanup_errors=True) as temporary:
                partial = Path(temporary) / "package.zip"
                _download(release, partial, cancelled, progress)
                _check_cancelled(cancelled)
                partial.replace(target)
            return target
        existing = _published_executable(destination, sha256=release.sha256)
        if existing is not None:
            return existing

        with TemporaryDirectory(prefix=".preparing-", dir=releases, ignore_cleanup_errors=True) as temporary:
            workspace = Path(temporary)
            archive = workspace / "package.zip"
            contents = workspace / "contents"
            _download(release, archive, cancelled, progress)
            _extract(archive, contents, cancelled)
            executable = _package_executable(contents)
            if executable is None:
                raise UpdateError(tr("Güncelleme paketinde Formatlas.exe veya çalışma dosyaları eksik."))
            _check_cancelled(cancelled)
            (contents / _PUBLICATION_MARKER).write_bytes(f"{release.version}\n{release.sha256}\n".encode("ascii"))
            try:
                contents.rename(destination)
            except OSError:
                # Another process can finish staging the same release first.
                existing = _published_executable(destination, sha256=release.sha256)
                if existing is None:
                    raise
                return existing
            return destination / executable.relative_to(contents)
    except OSError as exc:
        raise UpdateError(tr("Güncelleme Windows kullanıcı klasörüne hazırlanamadı.")) from exc


def prepared_update() -> Path | None:
    """Find the newest locally staged EXE without changing disk or accessing GitHub."""
    releases = _releases_directory()
    newest_version = _version_key(__version__)
    if releases is None or newest_version is None:
        return None
    if not all(_is_normal_path(path, directory=True) for path in (releases.parent.parent, releases.parent, releases)):
        return None
    newest = None
    try:
        for candidate in releases.iterdir():
            version = _version_key(candidate.name)
            if version is not None and version > newest_version:
                executable = _published_executable(candidate)
                if executable is not None:
                    newest_version = version
                    newest = executable
    except OSError:
        return None
    return newest
