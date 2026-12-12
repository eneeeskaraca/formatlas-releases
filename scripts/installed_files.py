"""Verify installed assets and generate WiX components and the update ZIP."""

import hashlib
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import uuid
import xml.etree.ElementTree as ET
from zipfile import ZipFile, ZIP_DEFLATED


def digest(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").digest()


def generate_manifest(internal, destination):
    root = ET.Element("Wix", xmlns="http://schemas.microsoft.com/wix/2006/wi")
    fragment = ET.SubElement(root, "Fragment")
    install = ET.SubElement(fragment, "DirectoryRef", Id="INSTALLDIR")
    group = ET.SubElement(fragment, "ComponentGroup", Id="RuntimeFiles")

    def add_directory(parent, folder):
        relative = folder.relative_to(internal.parent).as_posix()
        guid = uuid.uuid5(uuid.NAMESPACE_URL, "formatlas/windows/" + relative)
        directory = ET.SubElement(parent, "Directory", Id="d" + guid.hex, Name=folder.name)
        entries = sorted(folder.iterdir())
        files = [entry for entry in entries if entry.is_file()]
        if files or folder == internal:
            cid = "c" + guid.hex
            component = ET.SubElement(directory, "Component", Id=cid, Guid=str(guid), Win64="yes")
            ET.SubElement(group, "ComponentRef", Id=cid)
            ET.SubElement(component, "RegistryValue", Root="HKCU", Key=r"Software\Formatlas\Installation\Runtime",
                          Name=guid.hex, Type="integer", Value="1", KeyPath="yes")
            ET.SubElement(component, "RemoveFolder", Id="r" + guid.hex, On="uninstall")
            for file in files:
                fid = "f" + uuid.uuid5(guid, file.name).hex
                ET.SubElement(component, "File", Id=fid, Source=str(file), Name=file.name)
        else:
            # Empty intermediate directories still need a cleanup entry.
            ET.SubElement(install.find(".//Component"), "RemoveFolder", Id="r" + guid.hex,
                          Directory="d" + guid.hex, On="uninstall")
        for entry in entries:
            if entry.is_dir():
                add_directory(directory, entry)

    add_directory(install, internal)
    ET.ElementTree(root).write(destination, encoding="utf-8", xml_declaration=True)


def prepare(package, ffmpeg, caj, update=None):
    internal = package / "_internal"
    tools = internal / "formatlas/tools"
    files = [(tools / "ffmpeg" / name, ffmpeg / name)
             for name in ("bin/ffmpeg.exe", "bin/ffprobe.exe", "bin/ffplay.exe", "LICENSE", "README.txt")]
    files.append((tools / "caj2pdf/caj2pdf.exe", caj / "caj2pdf.exe"))
    for embedded, original in files:
        if digest(embedded) != digest(original):
            raise ValueError(f"Bundled file mismatch: {embedded}")
    if not (internal / "base_library.zip").is_file() or not (package / "Formatlas.exe").is_file():
        raise ValueError("Missing Formatlas runtime")
    generate_manifest(internal, package.parent / "Runtime.wxs")
    if update:
        with TemporaryDirectory(dir=update.parent) as temporary:
            staged = Path(temporary) / update.name
            with ZipFile(staged, "x", ZIP_DEFLATED, compresslevel=3, strict_timestamps=False) as archive:
                for path in sorted(package.rglob("*")):
                    if path.is_file():
                        archive.write(path, path.relative_to(package.parent).as_posix())
            staged.replace(update)


if __name__ == "__main__":
    prepare(*map(Path, sys.argv[1:]))
