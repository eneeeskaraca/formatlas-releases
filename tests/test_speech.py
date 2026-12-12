from pathlib import Path
import wave

import pytest

from formatlas.speech_tools import SpeechCancelled, SpeechError, SpeechOptions, installed_voices, read_speech_text, synthesize_speech


def test_speech_joins_windows_voice_chunks_and_keeps_output_on_retry(tmp_path: Path, monkeypatch):
    try:
        voices = installed_voices()
    except SpeechError:
        pytest.skip("Windows speech engine is unavailable")
    if not voices:
        pytest.skip("No local Windows voices are available")
    voice = voices[0]
    from formatlas import speech_tools

    split = speech_tools._speech_chunks
    monkeypatch.setattr(speech_tools, "_speech_chunks", lambda text: split(text, limit=55))
    source = tmp_path / "Örnek.txt"
    source.write_bytes(("Bu bir Türkçe seslendirme örneğidir. " * 4).encode("cp1254"))
    text = read_speech_text(source)
    assert "Türkçe" in text and len(speech_tools._speech_chunks(text)) > 1
    options = SpeechOptions(voice, rate=1.2, volume=90)
    marks = []
    output = synthesize_speech(text, tmp_path, source.stem, options, progress=marks.append)
    assert marks == sorted(marks) and marks[-1] == 1
    with wave.open(str(output), "rb") as speech:
        assert speech.getsampwidth() == 2 and speech.getnframes() > speech.getframerate()
        assert any(speech.readframes(speech.getnframes()))
    original = output.read_bytes()
    with pytest.raises(SpeechCancelled):
        synthesize_speech(text, tmp_path, source.stem, options, cancelled=lambda: True)
    assert set(tmp_path.iterdir()) == {source, output}
    assert output.read_bytes() == original
