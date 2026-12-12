import os
from pathlib import Path
from zipfile import ZipFile

from PySide6.QtCore import QSettings

import launch
from scripts import package_windows


def test_portable_tools_do_not_depend_on_exe_location(monkeypatch, tmp_path):
    tools = tmp_path / "Ek araçlar"
    calibre = tools / "Calibre Portable/Calibre"
    demucs = tools / "Formatlas-Demucs"
    for path in [calibre / "ebook-convert.exe", demucs / "Scripts/python.exe"]:
        path.parent.mkdir(parents=True)
        path.touch()
    settings = QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    settings.setValue("tools/directory", str(tools))
    monkeypatch.delenv("FORMATLAS_CALIBRE_DIR", raising=False)
    monkeypatch.setenv("FORMATLAS_DEMUCS_DIR", "custom")
    launch._set_local_tool_paths(settings)
    assert Path(os.environ["FORMATLAS_CALIBRE_DIR"]) == calibre
    assert os.environ["FORMATLAS_DEMUCS_DIR"] == "custom"


def test_portable_ignores_relative_tool_location(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    engine = tmp_path / "Calibre Portable/Calibre/ebook-convert.exe"
    engine.parent.mkdir(parents=True)
    engine.touch()
    settings = QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    settings.setValue("tools/directory", ".")
    monkeypatch.delenv("FORMATLAS_CALIBRE_DIR", raising=False)
    launch._set_local_tool_paths(settings)
    assert "FORMATLAS_CALIBRE_DIR" not in os.environ


def test_build_outputs_only_exe_and_compatible_update_when_requested(monkeypatch, tmp_path):
    monkeypatch.setattr(package_windows, "verify_package", lambda *args: b"embedded library")
    exe = tmp_path / "build.exe"
    target = tmp_path / "dist" / "Formatlas.exe"
    target.parent.mkdir()
    exe.write_bytes(b"portable")
    package_windows.package(exe, tmp_path, tmp_path, target)
    assert list(target.parent.iterdir()) == [target]
    assert target.read_bytes() == b"portable"
    exe.write_bytes(b"new portable")
    update = target.with_suffix(".zip")
    package_windows.package(exe, tmp_path, tmp_path, target, update)
    with ZipFile(update) as archive:
        assert archive.read("Formatlas/Formatlas.exe") == target.read_bytes() == b"new portable"
        assert archive.read("Formatlas/_internal/base_library.zip") == b"embedded library"

def test_installed_files_keep_nested_tools_and_work_as_an_update(tmp_path):
    import xml.etree.ElementTree as ET
    from scripts.installed_files import prepare
    from formatlas import updates

    package = tmp_path / "Formatlas"
    internal = package / "_internal"
    internal.mkdir(parents=True)
    (package / "Formatlas.exe").write_bytes(b"launcher")
    (internal / "base_library.zip").write_bytes(b"runtime")
    tools = internal / "formatlas/tools"
    for name in ("ffmpeg/bin/ffmpeg.exe", "ffmpeg/bin/ffprobe.exe", "ffmpeg/bin/ffplay.exe",
                 "ffmpeg/LICENSE", "ffmpeg/README.txt", "caj2pdf/caj2pdf.exe"):
        path = tools / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"tool")
    archive = tmp_path / "update.zip"
    prepare(package, tools / "ffmpeg", tools / "caj2pdf", archive)
    manifest = ET.parse(tmp_path / "Runtime.wxs")
    files = manifest.findall(".//{*}File")
    assert {Path(file.get("Source")) for file in files} == {f for f in internal.rglob("*") if f.is_file()}
    updates._extract(archive, tmp_path / "staged", lambda: False)
    assert updates._package_executable(tmp_path / "staged") == tmp_path / "staged/Formatlas/Formatlas.exe"
