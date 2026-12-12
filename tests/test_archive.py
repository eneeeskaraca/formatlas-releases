import zipfile
from itertools import count

import pytest

from formatlas.archive_tools import (
    ArchiveCreationCancelled, ExtractionCancelled, ExtractionError, archive_backend, create_archive, extract_archive,
)


@pytest.fixture
def backend():
    try:
        archive, _ = archive_backend()
        return archive
    except ExtractionError as error:
        pytest.skip(str(error))


def test_archives_extract_to_new_folders_and_keep_old_files(backend, tmp_path):
    content = b"Formatlas archive test"
    zip_path = tmp_path / "yedek.zip"
    with zipfile.ZipFile(zip_path, "w") as archive:
        archive.writestr("fotoğraflar/örnek.txt", content)
    first = extract_archive(zip_path)
    second = extract_archive(zip_path)
    assert first.file_count == 1
    assert second.destination.name == "yedek (1)"
    assert (first.destination / "fotoğraflar" / "örnek.txt").read_bytes() == content
    assert (second.destination / "fotoğraflar" / "örnek.txt").read_bytes() == content

    seven_zip = tmp_path / "arşiv.7z"
    with backend.file_writer(str(seven_zip), "7zip") as archive:
        archive.add_file_from_memory("deneme.txt", len(content), content)
    result = extract_archive(seven_zip)
    assert result.file_count == 1
    assert (result.destination / "deneme.txt").read_bytes() == content


@pytest.mark.parametrize("name", ["../escape.txt", "folder/../../escape.txt", "D:/escape.txt", "/escape.txt", "normal.txt:stream", "NUL.txt"])
def test_unsafe_archive_member_fails_without_publishing(backend, tmp_path, name):
    source = tmp_path / "invalid.zip"
    with zipfile.ZipFile(source, "w") as archive:
        archive.writestr("valid.txt", b"valid")
        archive.writestr(name, b"bad")
    destination = tmp_path / "dest"
    with pytest.raises(ExtractionError):
        extract_archive(source, destination)
    assert not list(destination.iterdir())
    assert not (tmp_path / "escape.txt").exists()


def test_cancelled_archive_is_not_published(backend, tmp_path):
    source = tmp_path / "cancel.zip"
    with zipfile.ZipFile(source, "w") as archive:
        archive.writestr("big.txt", b"a" * 1_000_000)
    destination = tmp_path / "dest"
    with pytest.raises(ExtractionCancelled):
        extract_archive(source, destination, cancelled=lambda: True)
    assert not list(destination.iterdir())


@pytest.mark.parametrize("archive_format", ("zip", "7z"))
def test_created_archive_round_trip_keeps_unicode_paths_and_empty_folders(backend, tmp_path, archive_format):
    folder = tmp_path / "Çekimler.2026"
    folder.mkdir()
    (folder / "Boş").mkdir()
    source = folder / "Işık.txt"
    content = "Bir arşiv içeriği".encode()
    source.write_bytes(content)
    destination = folder / "Yeni arşivler"
    first = create_archive([folder], destination, archive_format)
    assert first.name == f"Çekimler.2026.{archive_format}"
    unpacked = extract_archive(first, tmp_path / "Açılanlar")
    restored = unpacked.destination / folder.name
    assert (restored / "Işık.txt").read_bytes() == content
    assert (restored / "Boş").is_dir()
    assert not (restored / destination.name).exists()
    assert source.read_bytes() == content


@pytest.mark.parametrize("archive_format", ("zip", "7z"))
def test_archive_keeps_distinct_unicode_names(backend, tmp_path, archive_format):
    first, second = tmp_path / "Straße.txt", tmp_path / "Strasse.txt"
    first.write_text("first")
    second.write_text("second")
    archive = create_archive([first, second], tmp_path / "out", archive_format)
    unpacked = extract_archive(archive, tmp_path / "unpacked").destination
    assert (unpacked / first.name).read_text() == "first"
    assert (unpacked / second.name).read_text() == "second"


def test_archive_creation_can_cancel_while_writing(backend, tmp_path):
    source = tmp_path / "big.txt"
    source.write_bytes(b"a" * 1_000_000)
    destination = tmp_path / "dest"
    calls = count()
    with pytest.raises(ArchiveCreationCancelled):
        create_archive([source], destination, "zip", cancelled=lambda: next(calls) > 2)
    assert not list(destination.iterdir())
