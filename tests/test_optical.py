import wave

import pytest

from formatlas.media import MediaCancelled, MediaError, media_tool, probe
from formatlas.optical import DiscOptions, rip_disc


@pytest.fixture
def audio_cd(tmp_path):
    first = b"\x12\x08\x12\x08" * 588 * 3
    second = b"\x00\x06\x00\x06" * 588 * 4
    image = tmp_path / "Albüm.bin"
    image.write_bytes(first + second)
    cue = tmp_path / "Albüm.cue"
    cue.write_text(
        'FILE "Albüm.bin" BINARY\n  TRACK 01 AUDIO\n    INDEX 01 00:00:00\n'
        '  TRACK 02 AUDIO\n    INDEX 01 00:00:03\n',
        encoding="utf-8",
    )
    return cue, first, second


def test_audio_cd_wav_tracks_are_sample_exact_and_sources_are_unchanged(audio_cd, tmp_path):
    cue, first, second = audio_cd
    destination = tmp_path / "Sesler"
    destination.mkdir()
    existing = destination / "Parça 01.wav"
    existing.write_bytes(b"existing")
    transferred = rip_disc(DiscOptions(cue, "cd", "wav", destination))
    assert [output.name for output in transferred] == ["Parça 01 (1).wav", "Parça 02.wav"]
    for path, expected in zip(transferred, (first, second)):
        with wave.open(str(path)) as reader:
            assert (reader.getnchannels(), reader.getsampwidth(), reader.getframerate()) == (2, 2, 44_100)
            assert reader.readframes(reader.getnframes()) == expected
    assert existing.read_bytes() == b"existing"
    assert cue.with_suffix(".bin").read_bytes() == first + second


def test_choose_one_cd_track_and_encode_flac(audio_cd, tmp_path):
    try:
        media_tool("ffmpeg")
        media_tool("ffprobe")
    except MediaError as error:
        pytest.skip(str(error))
    cue, _first, second = audio_cd
    path, = rip_disc(DiscOptions(cue, "cd", "flac", tmp_path / "Ses", selection=2))
    assert path.name == "Parça 02.flac"
    media = probe(path)
    assert media.has_audio and media.video_size is None
    assert media.duration == pytest.approx(len(second) / (44_100 * 4), abs=0.00001)


def test_cancelled_cd_disc_leaves_no_partial_tracks(audio_cd, tmp_path):
    cue, *_ = audio_cd
    statuses = []
    destination = tmp_path / "Ses"
    with pytest.raises(MediaCancelled):
        rip_disc(DiscOptions(cue, "cd", "wav", destination), progress=statuses.append, cancelled=lambda: bool(statuses))
    assert not list(destination.iterdir())
