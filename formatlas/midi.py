"""Render Standard MIDI Files locally with FluidSynth and a sound bank."""

import os
import shutil
import struct
import wave
from pathlib import Path
from typing import Callable

from .i18n import tr
from .local_tools import ToolError, run_local_tool


MIDI_INPUTS = frozenset({"mid", "midi"})
MIDI_OPERATIONS = frozenset({"convert", "trim", "split", "join", "mix"})
SOUND_BANKS = frozenset({".sf2", ".sf3", ".dls"})
_FLUIDSYNTH = Path(".tools/Formatlas-FluidSynth/fluidsynth-v2.6.3-win10-x64-cpp11/bin/fluidsynth.exe")


def midi_engine() -> Path:
    configured = os.environ.get("FORMATLAS_FLUIDSYNTH_DIR")
    filename = "fluidsynth.exe" if os.name == "nt" else "fluidsynth"
    if configured:
        path = Path(configured).expanduser() / filename
        if path.is_file():
            return path
    for folder in Path(__file__).resolve().parents:
        engine = folder / _FLUIDSYNTH
        if engine.is_file():
            return engine
    if executable := shutil.which(filename):
        return Path(executable).resolve()
    raise ToolError(tr("MIDI desteği için Formatlas FluidSynth aracı kurulmalı."))


def _sound_bank(selection: Path | None) -> tuple[Path, bool]:
    if selection is None and (configured := os.environ.get("FORMATLAS_SOUNDFONT")):
        selection = Path(configured)
    if selection is None and (windows := os.environ.get("SystemRoot")):
        candidate = Path(windows) / "System32/drivers/gm.dls"
        if candidate.is_file():
            selection = candidate
    if selection is not None:
        selection = selection.expanduser()
    if selection is None or selection.suffix.lower() not in SOUND_BANKS or not selection.is_file():
        raise ToolError(tr("Bir SF2, SF3 veya DLS enstrüman bankası seçin."))
    source = selection.resolve()
    with source.open("rb") as bank:
        header = bank.read(12)
    if not header.startswith(b"RIFF") or header[8:12] not in (b"sfbk", b"DLS "):
        raise ToolError(tr("Seçilen enstrüman bankası okunamadı."))
    return source, header[8:12] == b"DLS "


def _check_midi(source: Path):
    with source.open("rb") as midi:
        header = midi.read(14)
        if len(header) != 14 or not header.startswith(b"MThd"):
            raise ToolError(tr("Standart MIDI dosyası okunamadı."))
        header_size, layout, tracks, timing = struct.unpack(">IHHH", header[4:])
        if header_size < 6 or layout > 2 or not tracks or not timing or (layout == 0 and tracks != 1):
            raise ToolError(tr("MIDI dosyasının başlığı geçersiz."))
        file_size = os.fstat(midi.fileno()).st_size
        offset = 8 + header_size
        while tracks and offset + 8 <= file_size:
            midi.seek(offset)
            chunk = midi.read(8)
            if len(chunk) != 8:
                break
            identifier, size = struct.unpack(">4sI", chunk)
            offset += 8 + size
            if offset > file_size:
                break
            if identifier == b"MTrk" and size:
                tracks -= 1
        if tracks:
            raise ToolError(tr("MIDI dosyasının nota parçaları eksik veya bozuk."))


def render_midi(
    source: Path, output: Path, soundfont: Path | None, *, cancelled: Callable[[], bool],
) -> None:
    _check_midi(source)
    engine = midi_engine()
    bank, is_dls = _sound_bank(soundfont)
    config = output.parent / "fluidsynth.conf"
    config.write_text("", encoding="utf-8")

    def check_diagnostic(line: str):
        if not line.startswith("fluidsynth: error:"):
            return
        # FluidSynth tries its SoundFont reader before falling back to the DLS reader.
        if is_dls and line == "fluidsynth: error: Not a SoundFont file":
            return
        detail = line.removeprefix("fluidsynth: error:").strip()
        raise ToolError(tr("MIDI işleme hatası. {detail}", detail=detail))

    run_local_tool([
        str(engine), "-n", "-i", "-f", str(config), "-T", "wav", "-O", "s16", "-r", "48000", "-g", ".65",
        "-F", str(output), str(bank), str(source),
    ], output.parent / "fluidsynth.log", cancelled=cancelled, on_line=check_diagnostic)
    try:
        with wave.open(str(output), "rb") as audio:
            if audio.getnframes() == 0 or not audio.readframes(1):
                raise ToolError(tr("MIDI dosyasında oluşturulabilir ses bulunamadı."))
    except (OSError, EOFError, wave.Error) as error:
        raise ToolError(tr("MIDI sesi oluşturulamadı.")) from error
