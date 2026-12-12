from dataclasses import replace
import os
import subprocess

import pytest

from formatlas import rename_tools
from formatlas.rename_tools import RenameError, RenameOptions, apply_rename, plan_rename, rename_issues


def test_rename_rules_preview_extensions_and_preserve_contents(tmp_path):
    first = tmp_path / "IMG_401.JPG"
    second = tmp_path / "IMG_405.PNG"
    first.write_bytes(b"first")
    second.write_bytes(b"second")
    plan = plan_rename([second, first], RenameOptions(
        find="IMG_", prefix="Tatil-", suffix="-son", start=7, digits=2, extension=".jpeg",
    ))
    assert [item.name for item in plan] == ["Tatil-405-son-07.jpeg", "Tatil-401-son-08.jpeg"]
    assert first.exists() and second.exists()
    assert rename_issues(plan) == ["", ""]
    undo = apply_rename(plan)
    assert [item.target.read_bytes() for item in plan] == [b"second", b"first"]
    apply_rename(undo)
    assert first.read_bytes() == b"first" and second.read_bytes() == b"second"


def test_case_only_and_swapping_existing_names(tmp_path):
    first, second = tmp_path / "A.txt", tmp_path / "B.txt"
    first.write_text("A")
    second.write_text("B")
    if os.name == "nt":
        subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
             '(Get-Item -LiteralPath $env:FORMATLAS_TEST_SOURCE).CreationTimeUtc = [datetime]"2019-01-01"'],
            env={**os.environ, "FORMATLAS_TEST_SOURCE": str(first)}, check=True,
        )
    a, b = plan_rename([first, second], RenameOptions())
    undo = apply_rename([replace(a, name="b.txt"), replace(b, name="a.txt")])
    assert {file.name: file.read_text() for file in tmp_path.iterdir()} == {"a.txt": "B", "b.txt": "A"}
    apply_rename(undo)
    assert {file.name: file.read_text() for file in tmp_path.iterdir()} == {"A.txt": "A", "B.txt": "B"}


def test_reserved_duplicate_and_existing_names_are_rejected(tmp_path):
    first, second, existing = [tmp_path / name for name in ("a.txt", "b.txt", "ALREADY.txt")]
    for file in (first, second, existing):
        file.write_text(file.name)
    with pytest.raises(RenameError, match="geçersiz"):
        apply_rename(plan_rename([first], RenameOptions(base="NUL")))
    with pytest.raises(RenameError, match="aynı adı"):
        apply_rename(plan_rename([first, second], RenameOptions(base="shared")))
    with pytest.raises(RenameError, match="zaten kullanılıyor"):
        apply_rename(plan_rename([first], RenameOptions(base="already")))
    assert {file.name for file in tmp_path.iterdir()} == {"ALREADY.txt", "a.txt", "b.txt"}


def test_rename_can_use_a_distinct_unicode_spelling(tmp_path):
    existing, source = tmp_path / "Strasse.txt", tmp_path / "draft.txt"
    existing.write_text("existing")
    source.write_text("draft")

    undo = apply_rename(plan_rename([source], RenameOptions(base="Straße")))
    assert (tmp_path / "Straße.txt").read_text() == "draft"
    assert existing.read_text() == "existing"
    apply_rename(undo)
    assert source.read_text() == "draft"


@pytest.mark.skipif(os.name != "nt", reason="Windows path aliases are case-insensitive")
def test_undo_restores_original_name_when_source_path_uses_different_case(tmp_path):
    original = tmp_path / "Original.JPG"
    original.write_text("photo")
    alias = tmp_path / "original.jpg"

    undo = apply_rename(plan_rename([alias], RenameOptions(case="upper")))
    assert [path.name for path in tmp_path.iterdir()] == ["ORIGINAL.JPG"]
    apply_rename(undo)
    assert [path.name for path in tmp_path.iterdir()] == ["Original.JPG"]
    assert original.read_text() == "photo"


def test_undo_checks_for_replaced_files(tmp_path):
    source = tmp_path / "source.txt"
    source.write_text("original")
    undo = apply_rename(plan_rename([source], RenameOptions(prefix="new-")))
    renamed = tmp_path / "new-source.txt"
    saved = renamed.rename(tmp_path / "saved.txt")
    renamed.write_text("replacement")
    with pytest.raises(RenameError, match="değiştirildi"):
        apply_rename(undo)
    assert not source.exists()
    assert renamed.read_text() == "replacement" and saved.read_text() == "original"


def test_midway_failure_reverts_completed_and_staged_names(tmp_path, monkeypatch):
    first, second = tmp_path / "a.txt", tmp_path / "b.txt"
    first.write_text("A")
    second.write_text("B")
    move = rename_tools._move

    def fail_second_output(source, target):
        if target.name == "new-b.txt":
            target.write_text("new file created by another program")
        move(source, target)

    monkeypatch.setattr(rename_tools, "_move", fail_second_output)
    with pytest.raises(RenameError, match="geri alındı"):
        apply_rename(plan_rename([first, second], RenameOptions(prefix="new-")))
    assert first.read_text() == "A" and second.read_text() == "B"
    assert (tmp_path / "new-b.txt").read_text() == "new file created by another program"
    assert not (tmp_path / "new-a.txt").exists()
    assert not list(tmp_path.glob(".formatlas-rename-*"))
