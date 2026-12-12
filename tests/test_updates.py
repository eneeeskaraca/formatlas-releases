from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import hashlib
import io
import json
from pathlib import Path
import stat
from threading import Barrier
from types import SimpleNamespace
from urllib.error import HTTPError
from urllib.request import Request
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

import pytest

from formatlas import updates


REPOSITORY = "owner/formatlas-releases"
API_URL = f"https://api.github.com/repos/{REPOSITORY}/releases/latest"
ASSET_NAME = "Formatlas-1.10.0-windows-x64.zip"
ASSET_URL = f"https://github.com/{REPOSITORY}/releases/download/v1.10.0/{ASSET_NAME}"


@pytest.fixture(autouse=True)
def update_environment(monkeypatch, tmp_path):
    monkeypatch.setattr(updates, "RELEASE_REPOSITORY", REPOSITORY)
    monkeypatch.setattr(updates, "__version__", "1.9.0")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(updates, "_open_url", unexpected_http_request)


def unexpected_http_request(request, **kwargs):
    pytest.fail(f"Unexpected HTTP request for {request.full_url}")


def release_metadata(**asset_overrides):
    asset = {
        "name": ASSET_NAME,
        "state": "uploaded",
        "browser_download_url": ASSET_URL,
        "digest": "sha256:" + "a" * 64,
        "size": 2500,
        **asset_overrides,
    }
    return {"tag_name": "v1.10.0", "draft": False, "prerelease": False, "assets": [asset]}


def serve_release(monkeypatch, metadata):
    def open_url(request, **kwargs):
        assert request.full_url == API_URL
        return io.BytesIO(json.dumps(metadata).encode())

    monkeypatch.setattr(updates, "_open_url", open_url)


def make_zip(extra_entries=(), *, include_internal=True):
    archive = io.BytesIO()
    with ZipFile(archive, "w", compression=ZIP_DEFLATED) as zipped:
        zipped.writestr("Formatlas/Formatlas.exe", b"example exe")
        if include_internal:
            zipped.writestr("Formatlas/_internal/base_library.zip", b"example library")
        for name, content in extra_entries:
            zipped.writestr(name, content)
    return archive.getvalue()


def serve_asset(monkeypatch, archive, *, version="1.10.0", before_response=None):
    name = f"Formatlas-{version}-windows-x64.zip"
    url = f"https://github.com/{REPOSITORY}/releases/download/v{version}/{name}"

    def open_url(request, **kwargs):
        assert request.full_url == url
        if before_response is not None:
            before_response()
        return io.BytesIO(archive)

    monkeypatch.setattr(updates, "_open_url", open_url)
    return updates.UpdateRelease(version, url, hashlib.sha256(archive).hexdigest(), len(archive))


def test_check_returns_newer_version_and_verified_asset_metadata(monkeypatch):
    serve_release(monkeypatch, release_metadata())

    assert updates.check_for_update() == updates.UpdateRelease("1.10.0", ASSET_URL, "a" * 64, 2500)


def test_check_accepts_unprefixed_version_and_matching_asset_url(monkeypatch):
    url = ASSET_URL.replace("/v1.10.0/", "/1.10.0/")
    metadata = release_metadata(browser_download_url=url)
    metadata["tag_name"] = "1.10.0"
    serve_release(monkeypatch, metadata)

    assert updates.check_for_update().url == url


def test_check_accepts_large_canonical_version_numbers(monkeypatch):
    version = "1.1000000000.0"
    name = f"Formatlas-{version}-windows-x64.zip"
    url = f"https://github.com/{REPOSITORY}/releases/download/v{version}/{name}"
    serve_release(monkeypatch, release_metadata(name=name, browser_download_url=url) | {"tag_name": f"v{version}"})

    assert updates.check_for_update().version == version


def test_check_requires_a_configured_publisher(monkeypatch):
    monkeypatch.setattr(updates, "RELEASE_REPOSITORY", "")

    with pytest.raises(updates.UpdateError, match="güncelleme adresi"):
        updates.check_for_update()


@pytest.mark.parametrize(
    "overrides",
    [
        {"tag_name": "v1.9.0"},
        {"tag_name": "v1.8.99"},
        {"tag_name": "v1.10.0-alpha"},
        {"tag_name": "v01.10.0"},
        {"prerelease": True},
        {"draft": True},
    ],
)
def test_check_ignores_unusable_tags_and_unreleased_builds(monkeypatch, overrides):
    serve_release(monkeypatch, release_metadata() | overrides)

    assert updates.check_for_update() is None


@pytest.mark.parametrize(
    "overrides",
    [
        {"name": "Formatlas-1.10.0-windows-arm64.zip"},
        {"browser_download_url": ASSET_URL.replace("https://", "http://")},
        {"browser_download_url": ASSET_URL.replace("github.com/owner", "github.com/other")},
        {"browser_download_url": ASSET_URL.replace("github.com", "github.com@example.org")},
        {"browser_download_url": ASSET_URL.replace("/v1.10.0/", "/v1.9.0/")},
        {"digest": None},
        {"digest": "sha256:" + "w" * 64},
        {"size": True},
        {"size": 10**12},
        {"state": "starter"},
    ],
)
def test_check_rejects_unsupported_or_unverifiable_assets(monkeypatch, overrides):
    serve_release(monkeypatch, release_metadata(**overrides))

    with pytest.raises(updates.UpdateError):
        updates.check_for_update()


def test_check_distinguishes_no_published_release_from_up_to_date(monkeypatch):
    def not_found(request, **kwargs):
        raise HTTPError(request.full_url, 404, "Not Found", {}, io.BytesIO())

    monkeypatch.setattr(updates, "_open_url", not_found)

    with pytest.raises(updates.UpdateError, match="yayımlanmış"):
        updates.check_for_update()


@pytest.mark.parametrize(
    "target",
    [
        "https://example.org/github-production-release-asset/1/asset",
        "http://release-assets.githubusercontent.com/github-production-release-asset/1/asset",
        "https://release-assets.githubusercontent.com@evil.test/github-production-release-asset/1/asset",
        "https://release-assets.githubusercontent.com/other-content/1/asset",
        ASSET_URL.replace("/owner/", "/someone-else/"),
    ],
)
def test_asset_redirect_blocks_unapproved_destinations(target):
    redirect = updates._ApprovedRedirects(download=True)

    with pytest.raises(updates.UpdateError):
        redirect.redirect_request(Request(ASSET_URL), None, 302, "Found", {}, target)


def test_asset_redirect_allows_github_signed_asset_url():
    redirect = updates._ApprovedRedirects(download=True)
    target = "https://release-assets.githubusercontent.com/github-production-release-asset/1/asset?sig=a%2B"

    assert redirect.redirect_request(Request(ASSET_URL), None, 302, "Found", {}, target).full_url == target


def test_check_redirect_does_not_follow_moved_repositories():
    redirect = updates._ApprovedRedirects(download=False)

    with pytest.raises(updates.UpdateError):
        redirect.redirect_request(Request(API_URL), None, 302, "Found", {}, API_URL.replace("/owner/", "/other/"))


def test_prepare_downloads_once_and_publishes_package_for_next_launch(monkeypatch, tmp_path):
    archive = make_zip()
    release = serve_asset(monkeypatch, archive)
    monkeypatch.setattr(updates, "_CHUNK_SIZE", len(archive) // 4)
    executable = tmp_path / "Formatlas" / "updates" / "releases" / "1.10.0" / "Formatlas" / "Formatlas.exe"
    percentages = []

    assert updates.prepare_update(release, progress=percentages.append) == executable
    assert percentages[0] == 0 and percentages[-1] == 100
    assert percentages == sorted(set(percentages))
    assert any(20 <= percent <= 30 for percent in percentages)
    assert executable.read_bytes() == b"example exe"
    assert (executable.parent / "_internal" / "base_library.zip").read_bytes() == b"example library"

    monkeypatch.setattr(updates, "_open_url", unexpected_http_request)
    assert updates.prepared_update() == executable
    assert updates.prepare_update(release) == executable


@pytest.mark.parametrize("override", [{"sha256": "b" * 64}, {"size": 5}, {"size": 3000}])
def test_prepare_does_not_publish_unverified_bytes(monkeypatch, tmp_path, override):
    release = serve_asset(monkeypatch, make_zip())
    percentages = []

    with pytest.raises(updates.UpdateError):
        updates.prepare_update(replace(release, **override), progress=percentages.append)

    assert 100 not in percentages
    assert updates.prepared_update() is None
    assert not list((tmp_path / "Formatlas" / "updates" / "releases").iterdir())


@pytest.mark.parametrize(
    "name",
    [
        "Formatlas/../../escape.txt",
        "/Formatlas/escape.txt",
        "Formatlas\\..\\escape.txt",
        "Formatlas/C:escape.txt",
        "Formatlas/Formatlas.exe:stream",
        "Formatlas/NUL.txt",
        "Formatlas/escape.txt.",
        "Formatlas/_Internal/case-alias.txt",
        "Formatlas/formatlas.exe",
    ],
)
def test_prepare_rejects_windows_path_aliases_and_traversal(monkeypatch, name):
    release = serve_asset(monkeypatch, make_zip([(name, b"unwanted")]))

    with pytest.raises(updates.UpdateError):
        updates.prepare_update(release)

    assert updates.prepared_update() is None


def test_prepare_rejects_symbolic_link_entries(monkeypatch):
    symlink = ZipInfo("Formatlas/test-link")
    symlink.create_system = 3
    symlink.external_attr = (stat.S_IFLNK | 0o777) << 16
    release = serve_asset(monkeypatch, make_zip([(symlink, b"../elsewhere")]))

    with pytest.raises(updates.UpdateError):
        updates.prepare_update(release)

    assert updates.prepared_update() is None


def test_prepare_rejects_a_package_without_the_bundled_runtime(monkeypatch):
    release = serve_asset(monkeypatch, make_zip(include_internal=False))

    with pytest.raises(updates.UpdateError):
        updates.prepare_update(release)

    assert updates.prepared_update() is None


def test_prepare_rejects_archives_over_the_unpacked_byte_limit(monkeypatch):
    monkeypatch.setattr(updates, "_MAX_UNPACKED_BYTES", 1024)
    release = serve_asset(monkeypatch, make_zip([("Formatlas/oversized", b"a" * 2048)]))

    with pytest.raises(updates.UpdateError):
        updates.prepare_update(release)

    assert updates.prepared_update() is None


def test_cancelled_download_leaves_no_published_version_and_can_be_retried(monkeypatch):
    downloading = False

    def start_download():
        nonlocal downloading
        downloading = True

    release = serve_asset(monkeypatch, make_zip(), before_response=start_download)

    with pytest.raises(updates.UpdateError, match="iptal"):
        updates.prepare_update(release, cancelled=lambda: downloading)

    assert updates.prepared_update() is None
    assert updates.prepare_update(release).is_file()


def test_concurrent_downloads_reuse_the_published_release(monkeypatch):
    start = Barrier(2, timeout=5)
    release = serve_asset(monkeypatch, make_zip(), before_response=start.wait)

    with ThreadPoolExecutor(max_workers=2) as executor:
        paths = list(executor.map(updates.prepare_update, [release, release]))

    assert paths[0] == paths[1] == updates.prepared_update()


def test_prepare_skips_relocated_update_directory_before_making_changes(monkeypatch, tmp_path):
    release = serve_asset(monkeypatch, make_zip())
    real_lstat = Path.lstat
    product = tmp_path / "Formatlas"
    product.mkdir()

    def mark_product_as_reparse_point(path):
        if path == product:
            return SimpleNamespace(st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT)
        return real_lstat(path)

    monkeypatch.setattr(Path, "lstat", mark_product_as_reparse_point)

    with pytest.raises(updates.UpdateError):
        updates.prepare_update(release)
    assert not (product / "updates").exists()


def test_prepared_lookup_is_read_only_and_skips_incomplete_or_old_versions(monkeypatch, tmp_path):
    assert updates.prepared_update() is None
    assert not list(tmp_path.iterdir())
    older = updates.prepare_update(serve_asset(monkeypatch, make_zip(), version="1.10.0"))
    newest = updates.prepare_update(serve_asset(monkeypatch, make_zip(), version="1.11.0"))
    unpublished = newest.parents[2] / "9.0.0" / "Formatlas"
    (unpublished / "_internal").mkdir(parents=True)
    (unpublished / "Formatlas.exe").write_bytes(b"unpublished")
    (unpublished / "_internal" / "base_library.zip").write_bytes(b"unpublished")

    assert updates.prepared_update() == newest
    (newest.parent / "_internal" / "base_library.zip").unlink()
    assert updates.prepared_update() == older
    monkeypatch.setattr(updates, "__version__", "1.10.0")
    assert updates.prepared_update() is None


def test_managed_update_uses_msi_and_preserves_portable_zip(monkeypatch, tmp_path):
    data = b"verified MSI payload"
    name = "Formatlas-1.10.0-Setup.msi"
    url = ASSET_URL.replace(ASSET_NAME, name)
    metadata = release_metadata()
    metadata["assets"].append(release_metadata(
        name=name, browser_download_url=url, size=len(data), digest="sha256:" + hashlib.sha256(data).hexdigest()
    )["assets"][0])
    serve_release(monkeypatch, metadata)
    assert updates.check_for_update().url == ASSET_URL
    monkeypatch.setattr(updates, "managed_version", lambda: "1.9.0")
    release = updates.check_for_update()
    assert release.url == url
    monkeypatch.setattr(updates, "_open_url", lambda *a, **kw: io.BytesIO(data))
    progress = []
    package = updates.prepare_update(release, progress=progress.append)
    assert package.read_bytes() == data and package.name == name
    assert progress[0] == 0 and progress[-1] == 100
    assert updates.prepared_update() is None
    with pytest.raises(updates.UpdateError):
        updates.prepare_update(replace(release, url=ASSET_URL))


def test_legacy_zip_can_align_windows_version_without_downgrade(monkeypatch):
    monkeypatch.setattr(updates, "__version__", "1.10.0")
    monkeypatch.setattr(updates, "managed_version", lambda: "1.9.0")
    name = "Formatlas-1.10.0-Setup.msi"
    serve_release(monkeypatch, release_metadata(name=name, browser_download_url=ASSET_URL.replace(ASSET_NAME, name)))
    assert updates.check_for_update().version == "1.10.0"
    for version in ("1.10.0", "1.11.0", None):
        monkeypatch.setattr(updates, "managed_version", lambda: version)
        assert updates.check_for_update() is None


def test_managed_update_rejects_zip_only_and_corrupt_installer(monkeypatch, tmp_path):
    monkeypatch.setattr(updates, "managed_version", lambda: "1.9.0")
    serve_release(monkeypatch, release_metadata())
    with pytest.raises(updates.UpdateError):
        updates.check_for_update()
    url = ASSET_URL.replace(ASSET_NAME, "Formatlas-1.10.0-Setup.msi")
    monkeypatch.setattr(updates, "_open_url", lambda *a, **kw: io.BytesIO(b"bad"))
    with pytest.raises(updates.UpdateError):
        updates.prepare_update(updates.UpdateRelease("1.10.0", url, "a" * 64, 3))
    assert not list(tmp_path.rglob("*.msi"))


def test_registered_install_and_verified_redirect_only(monkeypatch, tmp_path):
    import ctypes
    import sys
    from contextlib import nullcontext

    folder = tmp_path / "Windows path"
    folder.mkdir()
    exe = folder / "Formatlas.exe"
    exe.write_bytes(b"exe")
    released = updates.prepare_update(serve_asset(monkeypatch, make_zip()))
    monkeypatch.setattr(updates, "__version__", "1.10.0")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "platform", "win32")
    registry = SimpleNamespace(HKEY_CURRENT_USER=0, OpenKey=lambda *_: nullcontext(1),
                               QueryValueEx=lambda *_: (str(folder), 1))
    monkeypatch.setitem(sys.modules, "winreg", registry)

    def related(code, reserved, index, output):
        output.value = "registered"
        return 0

    def info(product, key, version, length):
        version.value = "1.9.0"
        return 0

    api = SimpleNamespace(MsiEnumRelatedProductsW=related, MsiGetProductInfoW=info)
    monkeypatch.setattr(ctypes, "windll", SimpleNamespace(msi=api), raising=False)
    for path, expected in ((exe, "1.9.0"), (released, "1.9.0"), (tmp_path / "unrelated.exe", None)):
        monkeypatch.setattr(sys, "executable", str(path))
        assert updates.managed_version() == expected
    (released.parents[1] / ".formatlas-verified").unlink()
    monkeypatch.setattr(sys, "executable", str(released))
    assert updates.managed_version() is None


def test_handoff_runs_outside_install_and_requires_registration(monkeypatch, tmp_path):
    runtime = tmp_path / "app" / "_internal"
    runtime.mkdir(parents=True)
    (runtime / "FormatlasMaintenance.exe").write_bytes(b"helper")
    monkeypatch.setattr(updates, "__file__", str(runtime / "formatlas" / "updates.py"))
    package = updates._releases_directory().parent / "Formatlas-1.10.0-Setup.msi"
    package.parent.mkdir(parents=True)
    package.write_bytes(b"data")
    release = updates.UpdateRelease("1.10.0", ASSET_URL.replace(ASSET_NAME, package.name), "a"*64, 4)
    calls = []
    monkeypatch.setattr(updates.subprocess, "Popen", lambda cmd, **kw: calls.append((cmd, kw)))
    monkeypatch.setattr(updates.subprocess, "CREATE_NO_WINDOW", 0, raising=False)
    with pytest.raises(updates.UpdateError):
        updates.hand_off_installer(release, package)
    monkeypatch.setattr(updates, "managed_version", lambda: "1.9.0")
    with pytest.raises(updates.UpdateError):
        updates.hand_off_installer(release, tmp_path / package.name)
    assert not calls
    updates.hand_off_installer(release, package)
    [(cmd, options)] = calls
    assert options["cwd"] == Path(cmd[0]).parent == package.parent
    assert Path(cmd[0]).read_bytes() == b"helper"
    assert cmd[1:] == ["apply", str(updates.os.getpid()), "1.10.0", "a"*64]

    calls.clear()
    updates.hand_off_installer(release, package, relaunch=True)
    [(relaunch_cmd, _)] = calls
    assert relaunch_cmd[1:] == ["apply", str(updates.os.getpid()), "1.10.0", "a"*64, "--relaunch"]
