import json
import math
import os
import shutil
import struct
import subprocess
import wave
from array import array
from fractions import Fraction
from pathlib import Path
from time import monotonic, sleep

import pytest
from PIL import Image, ImageChops, ImageStat

from formatlas import media, media_reverse
from formatlas.local_tools import ToolError
from formatlas.media import (
    MediaCancelled, MediaError, MediaOptions, _inspect_media, _run, _source_args, background_music_choices,
    media_tool, probe, process_media,
)
from formatlas.media_encoding import EncodingOptions
from formatlas.media_effects import MusicOptions, SubtitleOptions, WatermarkOptions
from formatlas.media_filters import EditOptions, VideoColorOptions
from formatlas.media_profiles import OutputProfile, load_profiles, save_profiles
from formatlas.media_pictures import FrameExportOptions, IntroOptions, PictureVideoOptions
from formatlas.media_tags import MediaTagOptions, embedded_covers
from formatlas.media_tracks import TrackOptions
from formatlas.media_window import MediaThread
from formatlas.midi import midi_engine
from formatlas.source_separation import separation_engine


@pytest.mark.parametrize("name", ["ffmpeg", "ffprobe"])
def test_media_tool_finds_packaged_binaries_without_a_system_install(tmp_path, monkeypatch, name):
    module_path = tmp_path / "_internal" / "formatlas" / "media.py"
    executable = name + (".exe" if os.name == "nt" else "")
    bundled = module_path.parent / "tools" / "ffmpeg" / "bin" / executable
    bundled.parent.mkdir(parents=True)
    bundled.touch()
    monkeypatch.setattr(media, "__file__", str(module_path))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    monkeypatch.delenv("FORMATLAS_FFMPEG_DIR", raising=False)

    assert media_tool(name) == bundled.resolve()

    override = tmp_path / "override" / executable
    override.parent.mkdir()
    override.touch()
    monkeypatch.setenv("FORMATLAS_FFMPEG_DIR", str(override.parent))

    assert media_tool(name) == override.resolve()


@pytest.fixture(scope="module")
def media_samples(tmp_path_factory):
    try:
        ffmpeg = media_tool("ffmpeg")
        media_tool("ffprobe")
    except MediaError as error:
        pytest.skip(str(error))
    root = tmp_path_factory.mktemp("media")
    paths = (root / "görüntü.mp4", root / "portre.mp4", root / "ses.wav")
    samples = [
        ["-f", "lavfi", "-i", "testsrc2=size=160x120:rate=30", "-f", "lavfi", "-i", "sine=frequency=440",
         "-t", "2", "-c:v", "libx264", "-c:a", "aac"],
        ["-f", "lavfi", "-i", "testsrc2=size=120x160:rate=24", "-t", "1", "-an", "-c:v", "libx264"],
        ["-f", "lavfi", "-i", "sine=frequency=660", "-t", "2"],
    ]
    for args, path in zip(samples, paths):
        subprocess.run([str(ffmpeg), "-hide_banner", "-loglevel", "error", *args, str(path)], check=True)
    return paths


@pytest.fixture(scope="module")
def multi_track_source(media_samples, tmp_path_factory):
    root = tmp_path_factory.mktemp("media-tracks")
    turkish = root / "Türkçe.srt"
    english = root / "English.vtt"
    turkish.write_text("1\n00:00:00,100 --> 00:00:00,900\nMerhaba\n", encoding="utf-8")
    english.write_text("WEBVTT\n\n00:00:00.200 --> 00:00:00.950\nHello\n", encoding="utf-8")
    output = root / "Çok kanallı.mkv"
    subprocess.run([
        str(media_tool("ffmpeg")), "-v", "error", "-i", str(media_samples[0]), "-i", str(media_samples[2]),
        "-i", str(turkish), "-i", str(english), "-map", "0:v", "-map", "0:a", "-map", "1:a",
        "-map", "2:s", "-map", "3:s", "-c:v", "copy", "-c:a", "aac", "-c:s:0", "srt", "-c:s:1", "ass",
        "-metadata:s:a:0", "language=tur", "-metadata:s:a:1", "language=eng", "-metadata:s:a:1", "title=Alternate",
        "-metadata:s:s:0", "language=tur", "-metadata:s:s:1", "language=eng", str(output),
    ], check=True)
    return output


def _packet_hashes(path, stream):
    data = subprocess.check_output([
        str(media_tool("ffprobe")), "-v", "error", "-select_streams", stream, "-show_packets", "-show_data_hash",
        "sha256", "-show_entries", "packet=data_hash", "-of", "json", str(path),
    ])
    return [packet["data_hash"] for packet in json.loads(data)["packets"]]


def test_split_media_tracks_keep_compressed_packets_and_support_exact_selection(multi_track_source, tmp_path):
    source = multi_track_source
    assert [(track.kind, track.ordinal) for track in probe(source).tracks] == [
        ("video", 1), ("audio", 1), ("audio", 2), ("subtitle", 1), ("subtitle", 2),
    ]
    folder, = process_media([source], MediaOptions("streams", "native", tmp_path))
    assert {path.name for path in folder.iterdir()} == {
        "video-01.mkv", "ses-01-tur.mka", "ses-02-eng.mka", "altyazi-01-tur.srt", "altyazi-02-eng.ass",
    }

    assert _packet_hashes(source, "a:1") == _packet_hashes(folder / "ses-02-eng.mka", "a:0")
    assert _packet_hashes(source, "v:0") == _packet_hashes(folder / "video-01.mkv", "v:0")
    assert "Hello" in (folder / "altyazi-02-eng.ass").read_text(encoding="utf-8")
    selected, = process_media([source], MediaOptions("streams", "native", tmp_path, tracks=TrackOptions(extract_indices=(3,))))
    assert selected != folder
    subtitle, = selected.iterdir()
    assert subtitle.name == "altyazi-01-tur.srt"
    assert "Merhaba" in subtitle.read_text(encoding="utf-8")


def test_extract_track_range_clips_crossing_subtitles_and_rebases_time(multi_track_source, tmp_path):
    settings = TrackOptions(extract_kinds=("audio", "subtitle"))
    options = MediaOptions("streams", "native", tmp_path, start=.35, end=.55, tracks=settings)
    folder, = process_media([multi_track_source], options)
    assert sorted(path.suffix for path in folder.iterdir()) == [".ass", ".mka", ".mka", ".srt"]
    text = (folder / "altyazi-01-tur.srt").read_text(encoding="utf-8")
    styled = (folder / "altyazi-02-eng.ass").read_text(encoding="utf-8")
    assert text == "1\n00:00:00,000 --> 00:00:00,200\nMerhaba\n"
    assert "Dialogue: 0,0:00:00.00,0:00:00.20,Default,,0,0,0,,Hello" in styled
    assert 0.17 <= probe(folder / "ses-01-tur.mka").duration <= 0.24

    empty = MediaOptions("streams", "native", tmp_path / "empty", start=1.4, end=1.6,
                         tracks=TrackOptions(extract_kinds=("subtitle",)))
    with pytest.raises(MediaError, match="zaman aralığında kaydedilecek"):
        process_media([multi_track_source], empty)
    assert not list(empty.output_dir.iterdir())


def test_music_separation_writes_four_aligned_stems(media_samples, tmp_path):
    try:
        separation_engine()
    except ToolError as error:
        pytest.skip(str(error))
    source = media_samples[2]
    progress = []
    options = MediaOptions("separate", "flac", tmp_path, four_stems=True)
    folder, = process_media([source], options, progress=progress.append)
    assert {item.name for item in folder.iterdir()} == {"vokal.flac", "davul.flac", "bas.flac", "diger.flac"}

    def pcm(path):
        data = subprocess.check_output([
            str(media_tool("ffmpeg")), "-v", "error", "-i", str(path), "-ac", "2", "-ar", "44100", "-f", "f32le", "-",
        ])
        return array("f", data)

    stems = [pcm(path) for path in folder.iterdir()]
    original = pcm(source)
    assert all(len(stem) == len(original) for stem in stems)
    assert max(abs(sum(parts) - expected) for expected, *parts in zip(original, *stems)) < 1e-6
    assert max(map(abs, pcm(folder / "vokal.flac"))) > 1e-5
    assert progress == sorted(progress) and progress[-1] == 1


def test_fast_trim_uses_source_keyframe_packets_and_copies_audio(media_samples, tmp_path):
    source = tmp_path / "Ana kare.mp4"
    subprocess.run([
        str(media_tool("ffmpeg")), "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=120x80:r=10:d=4",
        "-f", "lavfi", "-i", "sine=frequency=600:duration=4", "-c:v", "libx264", "-g", "10",
        "-keyint_min", "10", "-sc_threshold", "0", "-c:a", "aac", str(source),
    ], check=True)
    options = MediaOptions("fasttrim", "mkv", tmp_path, start=1.37, end=2.66)
    output, = process_media([source], options)
    info = probe(output)
    assert [track.codec for track in info.tracks] == ["h264", "aac"]
    packets = _packet_hashes(output, "v:0")
    original = _packet_hashes(source, "v:0")
    assert 0 < len(packets) < len(original)
    assert packets == original[10:10 + len(packets)]
    assert set(_packet_hashes(output, "a:0")).issubset(_packet_hashes(source, "a:0"))
    assert 1.25 <= info.duration <= 2.4


def test_fast_trim_can_copy_multiple_compatible_subtitle_and_audio_tracks(multi_track_source, tmp_path):
    options = MediaOptions("fasttrim", "mkv", tmp_path, start=0, end=1.2,
                           tracks=TrackOptions(all_audio=True, keep_subtitles=True))
    clipped, = process_media([multi_track_source], options)
    tracks = probe(clipped).tracks
    assert [(track.kind, track.codec, track.language) for track in tracks] == [
        ("video", "h264", ""), ("audio", "aac", "tur"), ("audio", "aac", "eng"),
        ("subtitle", "subrip", "tur"), ("subtitle", "ass", "eng"),
    ]
    assert _packet_hashes(clipped, "s:1") == _packet_hashes(multi_track_source, "s:1")
    with pytest.raises(MediaError, match="yeniden kodlanmadan aktarılamıyor"):
        process_media([multi_track_source], MediaOptions("fasttrim", "mp4", tmp_path, start=0, end=1.2,
                                                       tracks=TrackOptions(keep_subtitles=True)))


def test_mux_keeps_original_audio_and_video_when_added_track_is_shorter(multi_track_source, tmp_path):
    extra = tmp_path / "Ek ses.wav"
    with wave.open(str(extra), "wb") as audio:
        audio.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
        audio.writeframes(struct.pack("<800h", *range(800)))
    options = MediaOptions("mux", "mkv", tmp_path / "output", tracks=TrackOptions(mux_keep_source_audio=True))
    output, = process_media([multi_track_source, extra], options)
    original = probe(multi_track_source)
    info = probe(output)
    assert info.duration == pytest.approx(original.duration, abs=.04)
    assert [(track.codec, track.language) for track in info.tracks if track.kind == "audio"] == [
        ("aac", "tur"), ("aac", "eng"), ("pcm_s16le", ""),
    ]
    assert _packet_hashes(output, "v:0") == _packet_hashes(multi_track_source, "v:0")
    assert _packet_hashes(output, "a:1") == _packet_hashes(multi_track_source, "a:1")


def test_mux_loops_external_pcm_to_video_end_and_keeps_original_audio(media_samples, tmp_path):
    video = media_samples[0]
    audio = tmp_path / "Repeat.wav"
    pattern = struct.pack("<h", 4096) * 1000 + b"\0\0" * 1000
    with wave.open(str(audio), "wb") as source:
        source.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
        source.writeframes(pattern)
    options = MediaOptions("mux", "mkv", tmp_path / "output", mux_loop="audio",
                           tracks=TrackOptions(mux_keep_source_audio=True))
    merged, = process_media([video, audio], options)
    assert len([track for track in probe(merged).tracks if track.kind == "audio"]) == 2
    assert _packet_hashes(merged, "v:0") == _packet_hashes(video, "v:0")
    pcm = subprocess.check_output([
        str(media_tool("ffmpeg")), "-v", "error", "-i", str(merged), "-map", "0:a:1", "-f", "s16le", "-",
    ])
    assert pcm == pattern * 8


def test_mux_loops_video_packets_to_audio_end(media_samples, tmp_path):
    video = tmp_path / "Short.mp4"
    ffmpeg = str(media_tool("ffmpeg"))
    subprocess.run([
        ffmpeg, "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=160x120:r=4:d=0.5",
        "-c:v", "libx264", "-bf", "0", str(video),
    ], check=True)
    source = media_samples[2]
    options = MediaOptions("mux", "mkv", tmp_path / "output", mux_loop="video")
    merged, = process_media([video, source], options)
    assert probe(merged).duration == pytest.approx(2, abs=.03)
    assert _packet_hashes(merged, "v:0") == _packet_hashes(video, "v:0") * 4
    decoded = subprocess.check_output([ffmpeg, "-v", "error", "-i", str(merged), "-map", "0:a", "-f", "s16le", "-"])
    with wave.open(str(source), "rb") as original:
        assert decoded == original.readframes(original.getnframes())


def test_midi_queue_renders_audible_notes_with_windows_bank(media_samples, tmp_path, monkeypatch):
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication

    from formatlas.media_window import MediaWindow

    windows = os.environ.get("SystemRoot")
    if not windows or not (Path(windows) / "System32/drivers/gm.dls").is_file():
        pytest.skip("Windows MIDI enstrümanları bulunamadı.")
    try:
        midi_engine()
    except ToolError as error:
        pytest.skip(str(error))
    monkeypatch.delenv("FORMATLAS_SOUNDFONT", raising=False)
    source = tmp_path / "Piyano çalışması.MID"
    notes = bytes.fromhex("00 FF 51 03 07 A1 20 00 C0 00 00 90 3C 64 83 60 80 3C 20 00 FF 2F 00")
    midi = struct.pack(">4sIHHH4sI", b"MThd", 6, 0, 1, 480, b"MTrk", len(notes)) + notes
    source.write_bytes(midi)

    app = QApplication.instance() or QApplication([])
    settings = QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    window = MediaWindow(None, profile_settings=settings)
    window.output_dir = tmp_path / "output"
    window.add_paths([source])
    try:
        assert window.format.currentData() == "wav"
        assert not window.midi_controls.isHidden()
        window.format.setCurrentIndex(window.format.findData("flac"))
        window.start()
        deadline = monotonic() + 15
        while window.worker is not None and monotonic() < deadline:
            app.processEvents()
            sleep(.005)
        assert window.worker is None and not window.errors, window.notice.text()
        output, = window.outputs
        assert output.name == f"{source.stem}.flac"
        assert probe(output).sample_rate == 48000
        pcm = subprocess.check_output([
            str(media_tool("ffmpeg")), "-v", "error", "-i", str(output), "-t", "0.5", "-f", "s16le", "-",
        ], timeout=5)
        assert max(abs(sample) for sample in struct.unpack(f"<{len(pcm) // 2}h", pcm)) > 500
        assert source.read_bytes() == midi
        assert list(window.output_dir.iterdir()) == [output]
    finally:
        if window.worker is not None:
            window.worker.requestInterruption()
            window.worker.wait(5000)
            app.processEvents()
        window.close()


@pytest.mark.parametrize("include_track", (False, True))
def test_invalid_midi_does_not_publish_silent_audio(media_samples, tmp_path, monkeypatch, include_track):
    if include_track:
        windows = os.environ.get("SystemRoot")
        if not windows or not (Path(windows) / "System32/drivers/gm.dls").is_file():
            pytest.skip("Windows MIDI enstrümanları bulunamadı.")
        try:
            midi_engine()
        except ToolError as error:
            pytest.skip(str(error))
        monkeypatch.delenv("FORMATLAS_SOUNDFONT", raising=False)
    source = tmp_path / "bozuk.midi"
    header = struct.pack(">4sIHHH", b"MThd", 6, 0, 1, 480)
    source.write_bytes(header + (b"MTrk\0\0\0\x04abcd" if include_track else b""))
    destination = tmp_path / "output"
    with pytest.raises(MediaError, match="MIDI"):
        process_media([source], MediaOptions("convert", "wav", destination))
    assert not list(destination.iterdir())


def test_mux_photo_lasts_for_entire_audio_track(media_samples, tmp_path):
    source, audio = tmp_path / "Kapak.png", media_samples[2]
    with Image.new("RGB", (160, 120), "blue") as image:
        image.save(source)
    output, = process_media([source, audio], MediaOptions("mux", "mp4", tmp_path / "output"))
    info = probe(output)
    assert info.duration == pytest.approx(probe(audio).duration, abs=0.04)
    assert info.video_size == (160, 120) and info.has_audio
    with _read_rgb_frame(output) as frame:
        red, _, blue = frame.getpixel((80, 60))
    assert blue > 240 and red < 15


@pytest.mark.parametrize("fmt", ["flac", "mp4", "mkv"])
def test_media_tagging_round_trips_artwork_without_recoding_media(media_samples, tmp_path, fmt):
    source = tmp_path / f"Özgün.{fmt}"
    input_path = media_samples[2] if fmt == "flac" else media_samples[0]
    encoding = ["-c:a", "flac"] if fmt == "flac" else ["-c", "copy"]
    subprocess.run([
        str(media_tool("ffmpeg")), "-v", "error", "-i", str(input_path), *encoding,
        "-metadata", "artist=Özgün sanatçı", "-metadata", "title=Önceki başlık", str(source),
    ], check=True)
    before = source.read_bytes()
    cover = tmp_path / "Yeni kapak.png"
    with Image.new("RGBA", (54, 72), (50, 100, 200, 180)) as image:
        image.save(cover)
    stage = tmp_path / "output"
    edit = MediaTagOptions((("title", "Yeni başlık"), ("track", "3/12")), cover=cover)
    result, = process_media([source], MediaOptions("tags", "native", stage, tags=edit))
    tags = {key.lower(): value for key, value in _inspect_media(result)["format"]["tags"].items()}
    assert (tags["title"], tags["artist"], tags["track"]) == ("Yeni başlık", "Özgün sanatçı", "3/12")
    assert _packet_hashes(source, "a:0") == _packet_hashes(result, "a:0")
    if fmt != "flac":
        assert _packet_hashes(source, "V:0") == _packet_hashes(result, "V:0")

    exported, = process_media([result], MediaOptions("cover", "native", stage))
    with Image.open(cover) as original, Image.open(exported) as output:
        assert (output.size, output.mode, output.tobytes()) == (original.size, original.mode, original.tobytes())

    cleared, = process_media([result], MediaOptions("tags", "native", stage, tags=MediaTagOptions(clear_tags=True)))
    cleared_info = _inspect_media(cleared)
    assert "artist" not in {key.lower() for key in cleared_info["format"].get("tags", {})}
    assert len(embedded_covers(cleared_info["streams"])) == 1
    removed, = process_media([result], MediaOptions("tags", "native", stage, tags=MediaTagOptions(remove_cover=True)))
    assert not embedded_covers(_inspect_media(removed)["streams"])
    assert source.read_bytes() == before


@pytest.mark.parametrize(("fmt", "subtitle_codecs"), [("mkv", ["subrip", "ass"]), ("mp4", ["mov_text", "mov_text"])])
def test_convert_retains_source_languages_and_subtitle_codecs(multi_track_source, tmp_path, fmt, subtitle_codecs):
    options = MediaOptions("convert", fmt, tmp_path, tracks=TrackOptions(all_audio=True, keep_subtitles=True))
    converted, = process_media([multi_track_source], options)
    tracks = probe(converted).tracks
    assert [track.language for track in tracks if track.kind == "audio"] == ["tur", "eng"]
    assert next(track.title for track in tracks if track.kind == "audio" and track.ordinal == 2) == "Alternate"
    assert [(track.language, track.codec) for track in tracks if track.kind == "subtitle"] == list(
        zip(["tur", "eng"], subtitle_codecs),
    )
    selected, = process_media([multi_track_source], MediaOptions("convert", "mka", tmp_path,
                                                                tracks=TrackOptions(audio_number=2)))
    audio, = probe(selected).tracks
    assert (audio.language, audio.title, audio.codec) == ("eng", "Alternate", "flac")


def test_size_limited_conversion_retains_subtitles_with_audio_muted(multi_track_source, tmp_path):
    options = MediaOptions("convert", "mkv", tmp_path, encoding=EncodingOptions(limit_mib=0.15, mute=True),
                           tracks=TrackOptions(keep_subtitles=True))
    converted, = process_media([multi_track_source], options)
    assert converted.stat().st_size <= int(0.15 * 1024 * 1024)
    assert [track.kind for track in probe(converted).tracks] == ["video", "subtitle", "subtitle"]


def test_media_window_extracts_the_track_chosen_in_the_source_dialog(multi_track_source, tmp_path):
    from PySide6.QtCore import QEventLoop, QSettings, QTimer, Qt
    from PySide6.QtWidgets import QApplication

    from formatlas.media_window import MediaWindow

    app = QApplication.instance() or QApplication([])
    settings = QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    window = MediaWindow(None, profile_settings=settings)
    window.operation.setCurrentIndex(window.operation.findData("streams"))
    window.output_dir = tmp_path / "output"
    window.add_paths([multi_track_source])
    window.files.setCurrentRow(0)
    deadline = monotonic() + 10

    def choose_when_ready():
        dialog = app.activeModalWidget()
        if not dialog:
            return
        if dialog.worker:
            if monotonic() < deadline:
                QTimer.singleShot(15, choose_when_ready)
            else:
                dialog.reject()
            return
        for row in range(dialog.items.count()):
            check = Qt.CheckState.Checked if row == 2 else Qt.CheckState.Unchecked
            dialog.items.item(row).setCheckState(check)
        if dialog.apply.isEnabled():
            dialog.accept()
        else:
            dialog.reject()

    try:
        QTimer.singleShot(0, choose_when_ready)
        window.inspect_button.click()
        assert window.track_choices[multi_track_source] == (2,)
        window.start()
        assert window.worker, window.notice.text()
        loop = QEventLoop()
        window.worker.finished.connect(loop.quit)
        QTimer.singleShot(10000, loop.quit)
        loop.exec()
        assert window.worker is None and not window.errors, window.notice.text()
        folder, = window.outputs
        assert [path.name for path in folder.iterdir()] == ["ses-02-eng.mka"]
    finally:
        window.close()


def test_frame_preset_uses_exact_portrait_size_and_survives_saving():
    from PySide6.QtWidgets import QApplication

    from formatlas.media_window import EncodingPanel

    app = QApplication.instance() or QApplication([])
    panel = EncodingPanel()
    panel.configure("trim", "mp4")
    actions = panel.size_presets.menu().actions()
    next(action for action in actions if action.text().startswith("9:16")).trigger()
    options = panel.options()
    assert options.size == (720, 1280) and options.frame_mode == "pad-black"
    assert panel.size_label.text() == "Çıktı ölçüsü"
    profile = OutputProfile("Dikey klip", "mp4", options)
    assert load_profiles(save_profiles([profile])) == [profile]
    assert "Siyah kenarlık" in profile.details
    panel.configure("convert", "wav")
    assert panel.frame_mode.isHidden() and panel.options().frame_mode == "fit"
    panel.close()
    app.processEvents()


def test_cli_frame_layout_and_frame_export_use_separate_flags(media_samples, tmp_path, monkeypatch):
    import sys

    from formatlas.__main__ import media_cli

    source = str(media_samples[1])
    converted, exported = tmp_path / "convert", tmp_path / "frames"
    monkeypatch.setattr(sys, "argv", [
        "formatlas", "--media", "convert", source, "--format", "mp4", "--size", "160", "120",
        "--frame-layout", "pad-white", "--output", str(converted),
    ])
    assert media_cli() == 0
    assert probe(next(converted.glob("*.mp4"))).video_size == (160, 120)
    monkeypatch.setattr(sys, "argv", [
        "formatlas", "--media", "frames", source, "--format", "png", "--frame-mode", "interval",
        "--frame-interval", "0.3", "--end", "0.9", "--output", str(exported),
    ])
    assert media_cli() == 0
    assert len(list(exported.rglob("*.png"))) >= 2


def test_player_steps_to_adjacent_frames_and_marks_trim_range(media_samples, tmp_path):
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    from formatlas.player_window import PlayerWindow

    app = QApplication.instance() or QApplication([])
    source = tmp_path / "Önizleme.mp4"
    subprocess.run([
        str(media_tool("ffmpeg")), "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=120x90:r=4:d=2",
        "-c:v", "libx264", str(source),
    ], check=True)
    window = PlayerWindow(None, mark_range=True)
    window.show()

    def wait_for(condition):
        deadline = monotonic() + 5
        while not condition() and monotonic() < deadline:
            QTest.qWait(15)
        assert condition(), window.status.text()

    try:
        window.load(source, autoplay=False)
        wait_for(lambda: window.timeline.isEnabled() and window.player.duration() == 2000)
        window.player.pause()
        window.player.setPosition(751)
        wait_for(lambda: window.save.isEnabled() and window.sink.videoFrame().startTime() == 750_000)
        window.next_frame.click()
        wait_for(lambda: window.sink.videoFrame().startTime() == 1_000_000)
        window.previous_frame.click()
        wait_for(lambda: window.sink.videoFrame().startTime() == 750_000)

        starts, ends = [], []
        window.start_marked.connect(starts.append)
        window.end_marked.connect(ends.append)
        window.start_button.click()
        window.end_button.click()
        assert starts == [0.75] and ends == [1]
        assert not window.sink.videoFrame().toImage().isNull()
    finally:
        window.reject()
    assert window.player.source().isEmpty()
    app.processEvents()


def test_video_crop_region_drawn_on_rotated_preview_uses_displayed_pixels(media_samples, tmp_path):
    from PySide6.QtCore import QPoint, QSettings, QTimer, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    from formatlas.media_window import MediaWindow

    ffmpeg = str(media_tool("ffmpeg"))
    source = tmp_path / "quarters.mp4"
    rotated = tmp_path / "rotated.mp4"
    subprocess.run([
        ffmpeg, "-v", "error", "-f", "lavfi", "-i", "color=red:s=160x120:r=5:d=1",
        "-vf", "drawbox=80:0:80:60:green:t=fill,drawbox=0:60:80:60:blue:t=fill,drawbox=80:60:80:60:yellow:t=fill",
        "-c:v", "libx264", str(source),
    ], check=True)
    subprocess.run([
        ffmpeg, "-v", "error", "-display_rotation:v:0", "90", "-i", str(source), "-c", "copy", str(rotated),
    ], check=True)
    app = QApplication.instance() or QApplication([])
    settings = QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    window = MediaWindow(None, profile_settings=settings)
    window.operation.setCurrentIndex(window.operation.findData("crop"))
    window.format.setCurrentIndex(window.format.findData("mp4"))
    window.output_dir = tmp_path / "output"
    window.add_paths([rotated])
    window.files.setCurrentRow(0)
    sizes = []
    deadline = monotonic() + 6

    def draw_selection():
        dialog = app.activeModalWidget()
        if dialog is None:
            return
        canvas = dialog.canvas
        if canvas.image.isNull():
            if monotonic() < deadline:
                QTimer.singleShot(15, draw_selection)
            else:
                dialog.reject()
            return
        width, height = canvas.image.size().toTuple()
        sizes.append((width, height))
        bounds = canvas.image_bounds()

        def position(x, y):
            return QPoint(round(bounds.x() + x / width * bounds.width()),
                          round(bounds.y() + y / height * bounds.height()))

        start, end = position(50, 76), position(10, 12)
        QTest.mousePress(canvas, Qt.MouseButton.LeftButton, pos=start)
        QTest.mouseMove(canvas, end)
        QTest.mouseRelease(canvas, Qt.MouseButton.LeftButton, pos=end)
        dialog.apply_preview_button.click()

    try:
        QTimer.singleShot(0, draw_selection)
        window.pick_crop.click()
        assert sizes == [(120, 160)]
        assert [field.value() for field in window.region_fields] == [10, 12, 40, 64]
        window.start()
        deadline = monotonic() + 12
        while window.worker is not None and monotonic() < deadline:
            app.processEvents()
            sleep(.005)
        assert window.worker is None and not window.errors, window.notice.text()
        cropped, = window.outputs
        assert probe(cropped).video_size == (40, 64)
        image = tmp_path / "crop.png"
        subprocess.run([ffmpeg, "-v", "error", "-i", str(cropped), "-frames:v", "1", str(image)], check=True)
        with Image.open(image) as frame:
            red, green, blue = ImageStat.Stat(frame.convert("RGB")).mean
            assert green > 110 and red < 10 and blue < 10
    finally:
        if window.worker is not None:
            window.worker.requestInterruption()
            window.worker.wait(5000)
            app.processEvents()
        window.close()


@pytest.mark.parametrize(("operation", "fmt", "indices", "options", "dims", "durations"), [
    ("convert", "webm", [0], {}, (160, 120), [2.0]),
    ("convert", "mp3", [0], {}, None, [2.0]),
    ("trim", "mp4", [0], {"start": 0.3, "end": 1.2}, (160, 120), [0.9]),
    ("split", "mp4", [0], {"segment": 0.7}, (160, 120), [0.7, 0.7, 0.6]),
    ("crop", "mp4", [0], {"region": (10, 12, 90, 62)}, (90, 62), [2.0]),
    ("delogo", "mp4", [0], {"region": (10, 12, 20, 20)}, (160, 120), [2.0]),
    ("join", "mp4", [0, 1], {}, (160, 120), [3.0]),
    ("join", "wav", [2, 0], {}, None, [4.0]),
    ("mix", "flac", [0, 2], {}, None, [2.0]),
    ("mux", "mkv", [1, 2], {}, (120, 160), [1.0]),
    ("recover", "mkv", [0], {}, (160, 120), [2.0]),
])
def test_real_media_operations(media_samples, tmp_path, operation, fmt, indices, options, dims, durations):
    sources = [media_samples[i] for i in indices]
    before = [source.read_bytes() for source in sources]
    output = process_media(sources, MediaOptions(operation, fmt, tmp_path, **options))
    assert len(output) == len(durations)
    for path, duration in zip(output, durations):
        info = probe(path)
        assert info.video_size == dims
        assert info.has_audio
        assert info.duration == pytest.approx(duration, abs=0.08)
    assert [source.read_bytes() for source in sources] == before


def test_cancelled_media_removes_unpublished_parts(media_samples, tmp_path):
    values = []
    with pytest.raises(MediaCancelled):
        process_media([media_samples[0]], MediaOptions("split", "mp4", tmp_path, segment=0.3),
                      progress=values.append, cancelled=lambda: any(value > 0 for value in values))
    assert not list(tmp_path.iterdir())


def test_video_profile_changes_resolution_frame_rate_and_codec(media_samples, tmp_path):
    options = MediaOptions("convert", "mp4", tmp_path, encoding=EncodingOptions(codec="hevc", size=(80, 60), frame_rate=24))
    (output,) = process_media([media_samples[0]], options)
    assert probe(output).video_size == (80, 60)
    result = subprocess.check_output(
        [str(media_tool("ffprobe")), "-v", "error", "-select_streams", "v:0", "-show_streams", "-of", "json", str(output)],
    )
    stream = json.loads(result)["streams"][0]
    assert stream["codec_name"] == "hevc"
    assert Fraction(stream["avg_frame_rate"]) == 24


def test_video_keyframe_interval_changes_encoded_keyframe_positions(media_samples, tmp_path):
    options = MediaOptions("convert", "mp4", tmp_path, encoding=EncodingOptions(keyframe_interval=6, mute=True))
    output, = process_media([media_samples[0]], options)
    packets = subprocess.check_output([
        str(media_tool("ffprobe")), "-v", "error", "-select_streams", "v:0", "-show_packets", "-show_entries",
        "packet=pts_time,flags", "-of", "json", str(output),
    ])
    keyframes = [float(packet["pts_time"]) for packet in json.loads(packets)["packets"] if "K" in packet["flags"]]
    assert keyframes[:3] == pytest.approx([0, 0.2, 0.4], abs=.035)
    assert all(after - before <= .201 for before, after in zip(keyframes, keyframes[1:]))


def test_saved_output_profiles_keep_encoding_and_copy_variants():
    profiles = [
        OutputProfile("Küçük video", "mp4", EncodingOptions(size=(80, 60), frame_rate=24, mute=True)),
        OutputProfile("Akış", "m3u8", EncodingOptions(), hls_segment=0.5),
        OutputProfile("Kaynak ses", "mka", EncodingOptions()),
        OutputProfile("Kayıpsız ses", "m4a", EncodingOptions(audio_codec="alac", sample_format="s24")),
    ]
    assert load_profiles(save_profiles(profiles)) == profiles
    assert load_profiles('{"invalid": true}') == []
    with pytest.raises(MediaError, match="profil adı"):
        OutputProfile("../Başka klasör", "mp4", EncodingOptions())


def test_media_queue_reopens_a_moved_trim_with_profiles_effects_and_music(media_samples, tmp_path, monkeypatch):
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication

    from formatlas import media_window

    app = QApplication.instance() or QApplication([])
    root = tmp_path / "Medya işi"
    root.mkdir()
    sources = [root / path.name for path in media_samples]
    for existing, source in zip(media_samples, sources):
        shutil.copyfile(existing, source)
    settings = QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    original = media_window.MediaWindow(None, profile_settings=settings)
    original.operation.setCurrentIndex(original.operation.findData("trim"))
    original.format.setCurrentIndex(original.format.findData("mp4"))
    original.output_dir = root / "çıktı"
    original.add_paths(sources[:2])
    original.profiles[original.profile_key()] = [
        OutputProfile("Sabit çerçeve", "mp4", EncodingOptions(size=(160, 100), frame_mode="pad-white")),
        OutputProfile("Küçük", "mkv", EncodingOptions(size=(60, 80))),
    ]
    original.start_time.setValue(.1)
    original.end_time.setValue(.8)
    original.edits_panel.color_toggle.setChecked(True)
    original.edits_panel.brightness.setValue(9)
    original.music_toggle.setChecked(True)
    original.music_path.setText(str(sources[2]))
    original.music_repeat.setChecked(True)
    plan_file = root / "Video.fmtqueue"
    monkeypatch.setattr(media_window, "choose_queue_file", lambda owner, *, save: plan_file)
    original.save_plan_action.trigger()
    assert plan_file.is_file(), original.notice.text()
    original.close()

    moved = root.rename(tmp_path / "Taşınmış iş")
    plan_file = moved / plan_file.name
    loaded = media_window.MediaWindow(None, profile_settings=settings)
    try:
        loaded.load_queue()
        assert loaded.paths == [moved / source.name for source in sources[:2]]
        assert loaded.output_dir == moved / "çıktı"
        choices = loaded.conversion_options()
        assert [option.output_label for option in choices] == ["Sabit çerçeve", "Küçük"]
        assert choices[0].encoding.frame_mode == "pad-white"
        assert all(option.start == .1 and option.end == .8 for option in choices)
        assert all(option.edits.color.brightness == .09 for option in choices)
        assert all(option.music.source == moved / sources[2].name and option.music.repeat for option in choices)
        loaded.start()
        deadline = monotonic() + 15
        while loaded.worker is not None and monotonic() < deadline:
            app.processEvents()
            sleep(.005)
        assert loaded.worker is None and not loaded.errors, loaded.notice.text()
        assert len(loaded.outputs) == 4
        assert all(probe(path).has_audio for path in loaded.outputs)
        assert all(probe(path).video_size == (160, 100) for path in loaded.outputs if path.suffix == ".mp4")
        assert all(path.parent == moved / "çıktı" for path in loaded.outputs)

        payload = json.loads(plan_file.read_text(encoding="utf-8"))
        payload["options"]["configurations"][0]["segment"] = "not a number"
        plan_file.write_text(json.dumps(payload), encoding="utf-8")
        loaded.load_queue()
        assert len(loaded.outputs) == 4
        assert loaded.conversion_options() == choices
    finally:
        if loaded.worker is not None:
            loaded.worker.requestInterruption()
            loaded.worker.wait(5000)
            app.processEvents()
        loaded.close()


def test_profile_queue_keeps_successful_outputs_when_another_profile_fails(media_samples, tmp_path):
    source = media_samples[1]  # A video source without audio.
    before = source.read_bytes()
    options = [
        MediaOptions("convert", "mp4", tmp_path, encoding=EncodingOptions(size=(60, 80)), output_label="Küçük"),
        MediaOptions("convert", "mp3", tmp_path, output_label="Ses"),
        MediaOptions("convert", "mp4", tmp_path, output_label="Tam boy"),
    ]
    results, progress = [], []
    thread = MediaThread([source], options, False)
    thread.completed.connect(lambda *result: results.append(result))
    thread.progress.connect(progress.append)
    thread.run()
    (rows, outputs, failures), = results
    assert rows == [0]
    assert [path.name for path in outputs] == ["portre-Küçük.mp4", "portre-Tam boy.mp4"]
    assert [probe(path).video_size for path in outputs] == [(60, 80), (120, 160)]
    assert len(failures) == 1 and failures[0].startswith("Ses · ")
    assert progress == sorted(progress) and progress[-1] == 100
    assert list(sorted(tmp_path.iterdir())) == sorted(outputs)
    assert source.read_bytes() == before


def test_parallel_media_jobs_keep_each_output_when_names_collide(media_samples, tmp_path):
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    sources = []
    for index in range(3):
        folder = tmp_path / str(index)
        folder.mkdir()
        source = folder / "aynı.wav"
        shutil.copyfile(media_samples[2], source)
        sources.append(source)
    output = tmp_path / "output"
    worker = MediaThread(sources, [MediaOptions("convert", "flac", output)], False, workers=2)
    responses, progress = [], []
    worker.completed.connect(lambda *details: responses.append(details))
    worker.progress.connect(progress.append)
    worker.start()
    try:
        deadline = monotonic() + 10
        while worker.isRunning() and monotonic() < deadline:
            app.processEvents()
            sleep(.005)
        assert not worker.isRunning()
        app.processEvents()
    finally:
        if worker.isRunning():
            worker.requestInterruption()
            worker.wait(5000)
    assert {rows[0] for rows, _, _ in responses} == {0, 1, 2}
    assert all(not errors and len(outputs) == 1 for _, outputs, errors in responses)
    assert {path.name for path in output.iterdir()} == {"aynı.flac", "aynı (1).flac", "aynı (2).flac"}
    assert progress == sorted(progress) and progress[-1] == 100


def test_parallel_media_cancellation_does_not_start_queued_groups(tmp_path, monkeypatch):
    from threading import Event, Lock

    from formatlas import media_window

    started = []
    lock = Lock()
    both_started = Event()
    wake = Event()

    def hold(sources, options, *, progress, cancelled):
        with lock:
            started.append(sources[0])
            if len(started) == 2:
                both_started.set()
        assert wake.wait(5) and cancelled()
        raise MediaCancelled("İşlem durduruldu.")

    monkeypatch.setattr(media_window, "process_media", hold)
    sources = [tmp_path / f"file-{index}.mp4" for index in range(5)]
    worker = MediaThread(sources, [MediaOptions("convert", "mp4", tmp_path)], False, workers=2)
    worker.start()
    try:
        assert both_started.wait(5)
    finally:
        worker.requestInterruption()
        wake.set()
        worker.wait(5000)
    assert set(started) == set(sources[:2])


def test_video_size_limit_keeps_only_complete_outputs(media_samples, tmp_path):
    encoding = EncodingOptions(limit_mib=0.06, mute=True)
    (output,) = process_media([media_samples[0]], MediaOptions("convert", "mkv", tmp_path, encoding=encoding))
    assert output.stat().st_size <= int(0.06 * 1024 * 1024)
    assert not probe(output).has_audio
    assert list(tmp_path.iterdir()) == [output]


def test_video_size_limit_can_use_a_percentage_of_the_source_file(media_samples, tmp_path):
    source = media_samples[0]
    settings = EncodingOptions(limit_percent=75, audio_kbps=64, size=(140, 104))
    output, = process_media([source], MediaOptions("convert", "mp4", tmp_path, encoding=settings))
    assert output.stat().st_size <= source.stat().st_size * 75 // 100
    assert probe(output).has_audio
    with pytest.raises(MediaError, match="MiB ya da kaynak yüzdesi"):
        MediaOptions("convert", "mp4", tmp_path, encoding=EncodingOptions(limit_mib=.05, limit_percent=75))

    impossible = EncodingOptions(limit_mib=0.01)
    with pytest.raises(MediaError, match="çok düşük"):
        process_media([media_samples[0]], MediaOptions("convert", "mp4", tmp_path, encoding=impossible))
    assert list(tmp_path.iterdir()) == [output]


def test_size_split_keeps_video_frames_and_checks_each_file_size(media_samples, tmp_path):
    source = media_samples[0]
    maximum = 0.025
    progress = []
    parts = process_media([source], MediaOptions("split", "mp4", tmp_path, segment_mib=maximum), progress=progress.append)
    assert len(parts) > 1
    assert [part.name for part in parts] == [f"{source.stem}-{index:03}.mp4" for index in range(1, len(parts) + 1)]
    assert all(part.stat().st_size <= int(maximum * 1024 * 1024) and probe(part).has_audio for part in parts)
    assert sum(len(_packet_hashes(part, "v:0")) for part in parts) == len(_packet_hashes(source, "v:0"))
    assert progress == sorted(progress) and progress[-1] == 1


def test_size_split_pcm_preserves_all_samples_and_cancels_without_outputs(media_samples, tmp_path):
    source = media_samples[2]
    maximum = 0.01
    parts = process_media([source], MediaOptions("split", "wav", tmp_path / "files", segment_mib=maximum))

    def samples(path):
        with wave.open(str(path), "rb") as audio:
            return audio.readframes(audio.getnframes())

    assert len(parts) > 1 and all(part.stat().st_size <= int(maximum * 1024 * 1024) for part in parts)
    assert b"".join(samples(part) for part in parts) == samples(source)
    incomplete = tmp_path / "cancelled"
    progress = []
    with pytest.raises(MediaCancelled):
        process_media([source], MediaOptions("split", "wav", incomplete, segment_mib=maximum),
                      progress=progress.append, cancelled=lambda: any(value > 0 for value in progress))
    assert not list(incomplete.iterdir())


def test_audio_adjustments_set_sampling_channels_and_volume(media_samples, tmp_path):
    encoding = EncodingOptions(sample_rate=22050, channels=1, volume=0)
    (output,) = process_media([media_samples[0]], MediaOptions("convert", "wav", tmp_path, encoding=encoding))
    with wave.open(str(output)) as sample:
        assert sample.getframerate() == 22050
        assert sample.getnchannels() == 1
        assert set(sample.readframes(sample.getnframes())) == {0}


def test_m4a_alac_keeps_24_bit_pcm_samples(tmp_path):
    source = tmp_path / "24 bit WAV.wav"
    samples = [index * 923987 % 16_777_216 - 8_388_608 for index in range(9376)]
    original = b"".join(sample.to_bytes(3, "little", signed=True) for sample in samples)
    with wave.open(str(source), "wb") as audio:
        audio.setparams((2, 3, 48000, 0, "NONE", "not compressed"))
        audio.writeframes(original)
    options = MediaOptions("convert", "m4a", tmp_path, encoding=EncodingOptions(audio_codec="alac", sample_format="s24"))
    output, = process_media([source], options)
    audio, = probe(output).tracks
    assert audio.codec == "alac"
    decoded = subprocess.check_output([
        str(media_tool("ffmpeg")), "-v", "error", "-i", str(output), "-c:a", "pcm_s24le", "-f", "s24le", "-",
    ])
    assert decoded == original
    with pytest.raises(MediaError, match="bit hızı"):
        MediaOptions("convert", "m4a", tmp_path, encoding=EncodingOptions(audio_codec="alac", audio_kbps=192))


@pytest.mark.parametrize(("fmt", "sample", "codec", "depth"), [
    ("wav", "f32", "pcm_f32le", 32), ("flac", "s24", "flac", 24), ("wv", "s24", "wavpack", 24),
])
def test_audio_sample_format_matches_stream_storage(media_samples, tmp_path, fmt, sample, codec, depth):
    options = MediaOptions("convert", fmt, tmp_path, encoding=EncodingOptions(sample_format=sample))
    output, = process_media([media_samples[2]], options)
    stream, = _inspect_media(output)["streams"]
    assert stream["codec_name"] == codec
    assert int(stream.get("bits_per_raw_sample") or stream["bits_per_sample"]) == depth


@pytest.mark.parametrize(("mix", "repeat"), [(True, False), (True, True), (False, True)])
def test_conversion_background_music_mixes_or_replaces_and_can_repeat(media_samples, tmp_path, mix, repeat):
    video = media_samples[0]
    music = tmp_path / "Arka plan.wav"
    ffmpeg = str(media_tool("ffmpeg"))
    subprocess.run([ffmpeg, "-v", "error", "-f", "lavfi", "-i", "sine=f=880:d=0.375", str(music)], check=True)
    option = MusicOptions(music, 0.5, mix_with_source=mix, repeat=repeat)
    output, = process_media([video], MediaOptions("convert", "mp4", tmp_path / "out", music=option))
    assert probe(output).duration == pytest.approx(probe(video).duration, abs=.045)

    def tones(at):
        raw = subprocess.check_output([ffmpeg, "-v", "error", "-ss", str(at), "-i", str(output), "-t", "0.1",
                                       "-vn", "-ac", "1", "-ar", "8000", "-f", "f32le", "-"])
        waveform = array("f", raw)
        levels = []
        for frequency in (440, 880):
            step = math.tau * frequency / 8000
            real = sum(value * math.cos(index * step) for index, value in enumerate(waveform))
            imag = sum(value * math.sin(index * step) for index, value in enumerate(waveform))
            levels.append(math.hypot(real, imag))
        return levels

    first_source, first_background = tones(0.12)
    last_source, last_background = tones(1.25)
    assert (first_source > 20 and last_source > 20) if mix else (first_source < 2 and last_source < 2)
    assert first_background > 15
    assert (last_background > 15) if repeat else (last_background < 2)


def test_random_music_folder_keeps_the_same_track_across_output_profiles(media_samples, tmp_path, monkeypatch):
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication

    from formatlas import media
    from formatlas.media_window import MediaWindow

    monkeypatch.setattr(media, "shuffle", lambda paths: None)
    app = QApplication.instance() or QApplication([])
    ffmpeg = str(media_tool("ffmpeg"))
    library = tmp_path / "Müzik"
    library.mkdir()
    (library / "0-bozuk.wav").write_bytes(b"invalid soundtrack")
    shutil.copyfile(media_samples[1], library / "1-sessiz.mp4")
    for number, frequency in enumerate((880, 1200), start=2):
        subprocess.run([ffmpeg, "-v", "error", "-f", "lavfi", "-i", f"sine=f={frequency}:d=0.3",
                        str(library / f"{number}-müzik.wav")], check=True)

    settings = QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    window = MediaWindow(None, profile_settings=settings)
    window.output_dir = tmp_path / "output"
    window.add_paths(list(media_samples[:2]))
    window.format.setCurrentIndex(window.format.findData("mp4"))
    window.profiles[window.profile_key()] = [
        OutputProfile("Tam", "mp4", EncodingOptions()),
        OutputProfile("Küçük", "mp4", EncodingOptions(size=(80, 80))),
    ]
    window.music_toggle.setChecked(True)
    window.music_source.setCurrentIndex(window.music_source.findData("folder"))
    window.music_folder.setText(str(library))
    window.music_repeat.setChecked(True)
    window.music_with_source.setChecked(False)
    window.parallel_jobs.setValue(2)
    try:
        assert window.music_path.isHidden() and not window.music_folder.isHidden()
        window.start()
        assert window.worker is not None, window.notice.text()
        deadline = monotonic() + 15
        while window.worker is not None and monotonic() < deadline:
            app.processEvents()
            sleep(.005)
        assert window.worker is None and not window.errors, window.notice.text()
        assert len(window.outputs) == 4
        for source, expected in zip(media_samples, (88, 120)):
            outputs = [path for path in window.outputs if path.name.startswith(source.stem)]
            assert len(outputs) == 2
            for path in outputs:
                raw = subprocess.check_output([ffmpeg, "-v", "error", "-ss", "0.5", "-i", str(path), "-t", "0.1",
                                               "-vn", "-ac", "1", "-ar", "8000", "-f", "f32le", "-"])
                waveform = array("f", raw)
                crossings = sum(previous <= 0 < current for previous, current in zip(waveform, waveform[1:]))
                assert crossings == pytest.approx(expected, abs=3)
    finally:
        if window.worker is not None:
            window.worker.requestInterruption()
            window.worker.wait(5000)
            app.processEvents()
        window.close()


def test_random_music_folder_requires_a_file_with_audio(media_samples, tmp_path):
    (tmp_path / "invalid.wav").write_bytes(b"invalid")
    shutil.copyfile(media_samples[1], tmp_path / "silent.mp4")
    with pytest.raises(MediaError, match="ses kanalı bulunan"):
        background_music_choices(tmp_path, 1)
    with pytest.raises(MediaCancelled):
        background_music_choices(tmp_path, 1, cancelled=lambda: True)


def test_size_limit_can_keep_subtitles_and_mix_music_into_multiple_audio_tracks(multi_track_source, media_samples, tmp_path):
    options = MediaOptions("convert", "mkv", tmp_path, encoding=EncodingOptions(limit_mib=.15), music=MusicOptions(media_samples[2]),
                           tracks=TrackOptions(all_audio=True, keep_subtitles=True))
    output, = process_media([multi_track_source], options)
    assert output.stat().st_size <= int(.15 * 1024 * 1024)
    streams = [(track.kind, track.language) for track in probe(output).tracks]
    assert streams == [("video", ""), ("audio", "tur"), ("audio", "eng"), ("subtitle", "tur"), ("subtitle", "eng")]


def test_editing_applies_to_the_selected_trim_range(media_samples, tmp_path):
    source = media_samples[0]
    edits = EditOptions(speed=0.5, rotate=90, flip_horizontal=True, video_denoise=1, audio_denoise=1,
                        fade_in=0.35, fade_out=0.35)
    output, = process_media([source], MediaOptions("trim", "mp4", tmp_path, start=0.2, end=1.7, edits=edits))
    info = probe(output)
    assert info.duration == pytest.approx(3, abs=0.12)
    assert info.video_size == (120, 160) and info.has_audio

    pcm = subprocess.check_output([
        str(media_tool("ffmpeg")), "-v", "error", "-i", str(output), "-f", "s16le", "-ac", "1", "-ar", "8000", "-",
    ])

    def amplitude(offset: int, length: int) -> float:
        samples = [int.from_bytes(pcm[i:i + 2], "little", signed=True) for i in range(offset * 2, (offset + length) * 2, 2)]
        return sum(map(abs, samples)) / len(samples)

    middle = amplitude(8000, 800)
    assert middle > 10
    assert amplitude(0, 800) < middle * 0.4
    assert amplitude(len(pcm) // 2 - 800, 800) < middle * 0.5


def test_reverse_trim_preserves_stereo_samples_across_disk_blocks(media_samples, tmp_path, monkeypatch):
    monkeypatch.setattr(media_reverse, "_AUDIO_BLOCK", 4096)
    source = tmp_path / "Stereo.wav"
    frames = [struct.pack("<hh", i * 41 % 30000, i * 29 % 30000 - 15000) for i in range(5000)]
    with wave.open(str(source), "wb") as audio:
        audio.setparams((2, 2, 8000, 0, "NONE", "not compressed"))
        audio.writeframes(b"".join(frames))
    original = source.read_bytes()
    output, = process_media([source], MediaOptions("trim", "wav", tmp_path, start=0.125, end=0.5,
                                                   edits=EditOptions(reverse=True)))
    with wave.open(str(output), "rb") as audio:
        assert (audio.getnchannels(), audio.getframerate(), audio.getnframes()) == (2, 8000, 3000)
        assert audio.readframes(3000) == b"".join(reversed(frames[1000:4000]))
    assert source.read_bytes() == original
    assert set(tmp_path.iterdir()) == {source, output}


def test_reverse_video_keeps_frame_order_and_variable_timing(media_samples, tmp_path, monkeypatch):
    ffmpeg, ffprobe = media_tool("ffmpeg"), media_tool("ffprobe")
    source = tmp_path / "Variable.mkv"
    subprocess.run([
        str(ffmpeg), "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=80x60:rate=10",
        "-vf", "setpts='if(eq(N,0),0,if(eq(N,1),4,if(eq(N,2),5,if(eq(N,3),8,if(eq(N,4),9,13)))))'",
        "-frames:v", "6", "-fps_mode", "passthrough", "-enc_time_base", "filter", "-c:v", "ffv1", str(source),
    ], check=True)
    monkeypatch.setattr(media_reverse, "_VIDEO_BUFFER", 80 * 60 * 2 * 3)
    source_info = probe(source)

    def run(args, output, duration, progress, **kwargs):
        _run(ffmpeg, args, output, duration, progress, lambda: False, **kwargs)

    prepared = media_reverse.prepare_reverse(_source_args(source), source_info, source_info.duration, tmp_path / "parts",
                                             ffprobe, run, lambda _: None, lambda: False, video=True, audio=False)

    def frame_hashes(args):
        raw = subprocess.check_output([str(ffmpeg), "-v", "error", *args, "-map", "0:V:0",
                                       "-fps_mode", "passthrough", "-f", "framemd5", "-"])
        return [line.rsplit(b",", 1)[-1].strip() for line in raw.splitlines() if not line.startswith(b"#")]

    assert len(list((tmp_path / "parts").glob("reverse-*.nut"))) == 2
    assert frame_hashes(prepared.args) == frame_hashes(_source_args(source))[::-1]

    output, = process_media([source], MediaOptions("convert", "mp4", tmp_path, edits=EditOptions(reverse=True)))
    raw = subprocess.check_output([str(ffprobe), "-v", "error", "-select_streams", "v:0", "-show_entries",
                                   "frame=pts_time,duration_time", "-of", "json", str(output)])
    frames = json.loads(raw)["frames"]
    assert [float(frame["pts_time"]) for frame in frames] == pytest.approx([0, 0.1, 0.5, 0.6, 0.9, 1], abs=0.003)
    assert float(frames[-1]["duration_time"]) == pytest.approx(0.4, abs=0.003)


def test_reverse_cancellation_does_not_publish_a_partial_result(media_samples, tmp_path):
    marks = []
    with pytest.raises(MediaCancelled):
        process_media([media_samples[0]], MediaOptions("convert", "mp4", tmp_path, edits=EditOptions(reverse=True)),
                      progress=marks.append, cancelled=lambda: max(marks, default=0) > 0.2)
    assert marks and not list(tmp_path.iterdir())


def test_frame_export_uses_displayed_frame_and_limits_numbered_sequences(media_samples, tmp_path):
    ffmpeg = str(media_tool("ffmpeg"))
    source = tmp_path / "Clip 100 %.mp4"
    subprocess.run([
        ffmpeg, "-v", "error", "-f", "lavfi", "-i", "color=red:r=2:s=80x60:d=2",
        "-vf", "drawbox=0:0:80:60:blue:t=fill:enable='gte(t,0.5)'", "-g", "12", "-c:v", "libx264", str(source),
    ], check=True)
    out = tmp_path / "Kareler %"

    def pixel(path):
        with Image.open(path) as frame:
            assert frame.size == (80, 60)
            return frame.getpixel((40, 30))

    picture, = process_media([source], MediaOptions("frames", "png", out, frames=FrameExportOptions(start=0.25)))
    assert pixel(picture)[0] > 240 and pixel(picture)[2] < 15
    series, = process_media([source], MediaOptions("frames", "png", out, frames=FrameExportOptions("interval", 0.25, 1.75, 0.5)))
    files = sorted(series.iterdir())
    assert [file.name for file in files] == [f"kare-{index:08d}.png" for index in (1, 2, 3)]
    assert pixel(files[0])[0] > 240 and all(pixel(file)[2] > 240 for file in files[1:])
    all_frames, = process_media([source], MediaOptions("frames", "png", out, frames=FrameExportOptions("all", 0.5, 1.5)))
    assert all_frames != series and len(list(all_frames.iterdir())) == 2
    assert set(out.iterdir()) == {picture, series, all_frames}


def test_slideshow_uses_list_order_exif_and_soundtrack(media_samples, tmp_path):
    first, second = tmp_path / "Z first.jpg", tmp_path / "A second.png"
    exif = Image.Exif()
    exif[274] = 6
    with Image.new("RGB", (80, 40), (255, 0, 0)) as image:
        image.save(first, exif=exif)
    with Image.new("RGBA", (60, 60), (0, 0, 255, 255)) as image:
        image.save(second)
    source_bytes = [path.read_bytes() for path in (first, second, media_samples[2])]
    options = MediaOptions("slideshow", "mp4", tmp_path / "out", encoding=EncodingOptions(frame_rate=10),
                           picture_video=PictureVideoOptions(0.6, media_samples[2]))
    output, = process_media([first, second], options)
    info = probe(output)
    assert info.video_size == (40, 80) and info.has_audio
    assert info.duration == pytest.approx(1.2, abs=0.04)
    raw = subprocess.check_output([str(media_tool("ffmpeg")), "-v", "error", "-i", str(output), "-an",
                                   "-pix_fmt", "rgb24", "-f", "rawvideo", "-"])
    frame_size = 40 * 80 * 3
    center = (40 * 40 + 20) * 3
    assert len(raw) == frame_size * 12
    pixels = [raw[start + center:start + center + 3] for start in range(0, len(raw), frame_size)]
    assert all(pixel[0] > 240 and pixel[2] < 15 for pixel in pixels[:6])
    assert all(pixel[2] > 240 and pixel[0] < 15 for pixel in pixels[6:])
    assert [path.read_bytes() for path in (first, second, media_samples[2])] == source_bytes
    assert list(options.output_dir.iterdir()) == [output]


def test_two_pass_stabilization_reduces_jitter_and_keeps_audio(media_samples, tmp_path):
    ffmpeg = str(media_tool("ffmpeg"))
    filters = subprocess.check_output([ffmpeg, "-hide_banner", "-filters"])
    if b"vidstabdetect" not in filters or b"vidstabtransform" not in filters:
        pytest.skip("FFmpeg does not include libvidstab")
    source = tmp_path / "shaky.mp4"
    subprocess.run([
        ffmpeg, "-v", "error", "-filter_threads", "1", "-f", "lavfi", "-i", "testsrc2=size=400x300:rate=30",
        "-f", "lavfi", "-i", "sine=frequency=550", "-t", "3", "-vf",
        "loop=loop=100:size=1:start=0,crop=320:240:40+10*sin(8*t):30+8*sin(11*t)",
        "-c:v", "libx264", "-c:a", "aac", str(source),
    ], check=True)
    settings = MediaOptions("convert", "mp4", tmp_path / "out", edits=EditOptions(stabilization=2))
    output, = process_media([source], settings)
    assert probe(output).video_size == (320, 240) and probe(output).has_audio
    assert probe(output).duration == pytest.approx(3, abs=0.06)

    def mean_frame_change(path):
        raw = subprocess.check_output([
            ffmpeg, "-v", "error", "-i", str(path), "-an", "-vf", "scale=160:120", "-pix_fmt", "gray", "-f", "rawvideo", "-",
        ])
        size = 160 * 120
        frames = [Image.frombytes("L", (160, 120), raw[i:i + size]).crop((20, 15, 140, 105)) for i in range(0, len(raw), size)]
        differences = [ImageStat.Stat(ImageChops.difference(a, b)).mean[0] for a, b in zip(frames, frames[1:])]
        return sum(differences) / len(differences)

    assert mean_frame_change(output) < 0.8 * mean_frame_change(source)
    assert list(settings.output_dir.iterdir()) == [output]


def test_hls_package_can_be_reopened_and_keeps_existing_output(media_samples, tmp_path):
    options = MediaOptions("convert", "m3u8", tmp_path, hls_segment=0.5)
    (first,) = process_media([media_samples[0]], options)
    (second,) = process_media([media_samples[0]], options)
    assert first.name == second.name == "index.m3u8"
    assert second.parent != first.parent
    manifest = first.read_text(encoding="utf-8")
    segments = [line for line in manifest.splitlines() if line.endswith(".ts")]
    assert segments == [f"segment{index:06d}.ts" for index in range(4)]
    assert all((first.parent / name).is_file() for name in segments)
    assert "#EXT-X-ENDLIST" in manifest
    assert probe(first).duration == pytest.approx(2.0, abs=0.1)
    (restored,) = process_media([second], MediaOptions("convert", "mp4", tmp_path))
    assert probe(restored).video_size == (160, 120)
    assert probe(restored).has_audio


def test_local_hls_rejects_playlist_with_external_segments(media_samples, tmp_path):
    manifest = tmp_path / "remote.m3u8"
    manifest.write_text(
        "#EXTM3U\n#EXTINF:1.0,\nhttps://example.invalid/segment.ts\n#EXT-X-ENDLIST\n",
        encoding="utf-8",
    )
    with pytest.raises(MediaError, match="aynı klasörde"):
        probe(manifest)


def test_join_applies_gif_palette_to_the_entire_clip(media_samples, tmp_path):
    encoding = EncodingOptions(frame_rate=10, size=(80, 60))
    (output,) = process_media(list(media_samples[:2]), MediaOptions("join", "gif", tmp_path, encoding=encoding))
    with Image.open(output) as animation:
        assert animation.size == (80, 60)
        assert animation.n_frames == 30
        assert animation.info["duration"] == 100


def test_join_inserts_intro_ahead_of_video_without_shifting_audio_early(media_samples, tmp_path):
    source = media_samples[0]
    intro = IntroOptions("Kısa film", "Hazırlayan Enes", 0.4)
    options = MediaOptions("join", "mp4", tmp_path / "out", encoding=EncodingOptions(frame_rate=10), intro=intro)
    output, = process_media([source], options)
    info = probe(output)
    assert info.video_size == (160, 120) and info.has_audio
    assert info.duration == pytest.approx(2.4, abs=.04)
    with _read_rgb_frame(output, .15) as card:
        assert all(abs(value - base) <= 5 for value, base in zip(card.getpixel((2, 2)), (23, 35, 52)))
        assert sum(min(pixel) > 170 for pixel in card.get_flattened_data()) > 50
    pcm = subprocess.check_output([str(media_tool("ffmpeg")), "-v", "error", "-i", str(output), "-vn", "-ac", "1",
                                   "-ar", "8000", "-f", "f32le", "-"])
    samples = array("f", pcm)
    assert max(map(abs, samples[:2000])) < .005
    assert max(map(abs, samples[5000:6500])) > .07


@pytest.mark.parametrize("fmt", ["ts", "mts", "m2ts"])
def test_transport_stream_copy_join_keeps_every_frame_in_order(media_samples, tmp_path, fmt):
    ffmpeg = str(media_tool("ffmpeg"))
    paths = [tmp_path / f"Klip '{color} ç.{fmt}" for color in ("red", "blue")]
    transport = ["-mpegts_m2ts_mode", "1"] if fmt != "ts" else []
    for path, color in zip(paths, ("red", "blue")):
        subprocess.run([
            ffmpeg, "-v", "error", "-f", "lavfi", "-i", f"color={color}:s=120x80:r=25:d=0.4",
            "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=0.4",
            "-c:v", "libx264", "-c:a", "ac3", "-f", "mpegts", *transport, str(path),
        ], check=True)
    output, = process_media(paths, MediaOptions("join", fmt, tmp_path / "out", join_copy=True))
    assert output.suffix == f".{fmt}" and probe(output).has_audio
    raw = subprocess.check_output([
        ffmpeg, "-v", "error", "-i", str(output), "-map", "0:v:0", "-an", "-fps_mode", "passthrough", "-pix_fmt", "rgb24",
        "-f", "rawvideo", "-",
    ])
    frame_size = 120 * 80 * 3
    center = (40 * 120 + 60) * 3
    colors = [raw[offset + center:offset + center + 3] for offset in range(0, len(raw), frame_size)]
    assert len(colors) == 20
    assert all(color[0] > 240 and color[2] < 10 for color in colors[:10])
    assert all(color[2] > 240 and color[0] < 10 for color in colors[10:])


def test_audio_join_inserts_exact_silence_after_reordered_sources(media_samples, tmp_path):
    from PySide6.QtCore import QSettings, QTimer
    from PySide6.QtWidgets import QApplication

    from formatlas.media_window import MediaWindow

    sources = [tmp_path / f"{name}.wav" for name in ("A", "B", "C")]
    data = [struct.pack("<hh", index * 3000, -index * 2000) * 480 for index in (1, 2, 3)]
    for path, pcm in zip(sources, data):
        with wave.open(str(path), "wb") as source:
            source.setparams((2, 2, 48000, 0, "NONE", "not compressed"))
            source.writeframes(pcm)
    app = QApplication.instance() or QApplication([])
    settings = QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    window = MediaWindow(None, profile_settings=settings)
    window.operation.setCurrentIndex(window.operation.findData("join"))
    window.format.setCurrentIndex(window.format.findData("wav"))
    window.output_dir = tmp_path / "output"
    window.add_paths(sources)

    def set_gaps():
        dialog = app.activeModalWidget()
        if dialog is not None:
            dialog.fields[sources[0]].setValue(.012)
            dialog.fields[sources[1]].setValue(.033)
            dialog.accept()

    try:
        assert window.join_gaps_button.isEnabled() and not window.join_gaps_button.isHidden()
        QTimer.singleShot(0, set_gaps)
        window.join_gaps_button.click()
        window.files.setCurrentRow(1)
        window.move_up.click()
        assert window.paths == [sources[1], sources[0], sources[2]]
        window.start()
        deadline = monotonic() + 12
        while window.worker is not None and monotonic() < deadline:
            app.processEvents()
            sleep(.005)
        assert window.worker is None and not window.errors, window.notice.text()
        merged, = window.outputs
        with wave.open(str(merged), "rb") as output:
            assert output.getframerate() == 48000 and output.getnchannels() == 2
            assert output.readframes(output.getnframes()) == (
                data[1] + bytes(1584 * 4) + data[0] + bytes(576 * 4) + data[2]
            )
    finally:
        if window.worker is not None:
            window.worker.requestInterruption()
            window.worker.wait(5000)
            app.processEvents()
        window.close()


def test_audio_join_preserves_selected_surround_layout_and_sample_rate(media_samples, tmp_path):
    ffmpeg = str(media_tool("ffmpeg"))
    sources = [tmp_path / name for name in ("first.wav", "second.wav")]
    even = struct.pack("<6h", 1000, 500, 750, 250, 1250, 1500)
    odd = struct.pack("<6h", -3000, -2000, -4000, -1000, -5000, -6000)
    pcm = (
        (even + odd) * 480,
        struct.pack("<6h", -100, -200, -300, -400, -500, -600) * 960,
    )
    for path, samples in zip(sources, pcm):
        subprocess.run([
            ffmpeg, "-v", "error", "-f", "s16le", "-ar", "96000", "-ch_layout", "5.1", "-i", "pipe:0",
            "-c:a", "pcm_s16le", str(path),
        ], input=samples, check=True)

    encoding = EncodingOptions(sample_rate=96000, channels=6)
    output, = process_media(sources, MediaOptions("join", "wav", tmp_path / "out", encoding=encoding, join_gaps=(0.0025,)))
    info = probe(output)
    assert (info.sample_rate, info.audio_channels, info.audio_layout) == (96000, 6, "5.1")
    result = subprocess.check_output([ffmpeg, "-v", "error", "-i", str(output), "-f", "s16le", "pipe:1"])
    assert result == pcm[0] + bytes(240 * 12) + pcm[1]


def test_copy_join_preserves_pcm_order_and_rejects_different_stream_settings(media_samples, tmp_path):
    sources = []
    patterns = ([1, -2] * 2400, [-3, 4] * 2400, [5, -6] * 2400)
    for index, values in enumerate(patterns):
        source = tmp_path / f"Ses {index}.wav"
        with wave.open(str(source), "wb") as audio:
            audio.setparams((1, 2, 16000 if index == 2 else 8000, 0, "NONE", "not compressed"))
            audio.writeframes(struct.pack(f"<{len(values)}h", *values))
        sources.append(source)
    options = MediaOptions("join", "wav", tmp_path / "out", join_copy=True)
    output, = process_media(sources[:2], options)
    with wave.open(str(output), "rb") as joined:
        assert joined.getframerate() == 8000 and joined.getnframes() == 9600
        assert struct.unpack("<9600h", joined.readframes(9600)) == tuple(patterns[0] + patterns[1])
    with pytest.raises(MediaError, match="aynı akış biçimine sahip değil"):
        process_media([sources[0], sources[2]], options)
    assert list(options.output_dir.iterdir()) == [output]


@pytest.mark.parametrize(("seconds", "picture_frames"), [(0.4, 4), (0, 1)])
def test_join_interleaves_photos_with_video_and_keeps_video_audio(media_samples, tmp_path, seconds, picture_frames):
    photo, title = tmp_path / "Başlangıç.jpg", tmp_path / "Bitiş.webp"
    exif = Image.Exif()
    exif[274] = 6
    with Image.new("RGB", (80, 40), "red") as image:
        image.save(photo, exif=exif)
    with Image.new("RGBA", (40, 40), "blue") as image:
        image.save(title, lossless=True)
    video = media_samples[0]
    options = MediaOptions("join", "mp4", tmp_path / "output", encoding=EncodingOptions(frame_rate=10),
                           picture_video=PictureVideoOptions(seconds))
    output, = process_media([photo, video, title], options)
    info = probe(output)
    assert info.video_size == (40, 80) and info.has_audio
    assert info.duration == pytest.approx((20 + picture_frames * 2) / 10, abs=0.05)

    ffmpeg = str(media_tool("ffmpeg"))
    pixels = subprocess.check_output([ffmpeg, "-v", "error", "-i", str(output), "-an", "-pix_fmt", "rgb24", "-f", "rawvideo", "-"])
    frame_size = 40 * 80 * 3
    center = (40 * 40 + 20) * 3
    colors = [pixels[offset + center:offset + center + 3] for offset in range(0, len(pixels), frame_size)]
    assert len(colors) == 20 + picture_frames * 2
    assert all(red > 240 and blue < 15 for red, _, blue in colors[:picture_frames])
    assert all(red < 15 and blue > 240 for red, _, blue in colors[-picture_frames:])

    audio = subprocess.check_output([ffmpeg, "-v", "error", "-i", str(output), "-vn", "-ac", "1", "-ar", "8000", "-f", "s16le", "-"])
    samples = struct.unpack(f"<{len(audio) // 2}h", audio)
    assert max(map(abs, samples[:600])) < 50
    assert max(map(abs, samples[8000:9600])) > 1000


@pytest.fixture
def black_clip(media_samples, tmp_path):
    path = tmp_path / "Klip %' ç.mp4"
    subprocess.run([
        str(media_tool("ffmpeg")), "-v", "error", "-f", "lavfi", "-i", "color=black:s=160x120:r=25",
        "-t", "1", "-c:v", "libx264", str(path),
    ], check=True)
    return path


def _read_rgb_frame(path, seconds=0.4):
    data = subprocess.check_output([
        str(media_tool("ffmpeg")), "-v", "error", "-ss", str(seconds), "-i", str(path), "-frames:v", "1",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
    ])
    return Image.frombytes("RGB", (160, 120), data)


@pytest.mark.parametrize("mode", ("pad-black", "pad-white", "crop", "stretch"))
def test_slideshow_uses_selected_frame_size_and_layout(media_samples, tmp_path, mode):
    source = tmp_path / "Portrait.png"
    with Image.new("RGB", (80, 120), (0, 180, 0)) as image:
        image.paste((255, 0, 0), (0, 0, 80, 20))
        image.save(source)

    encoding = EncodingOptions(size=(160, 120), frame_mode=mode)
    output, = process_media([source], MediaOptions("slideshow", "mp4", tmp_path / "out", encoding=encoding))

    assert probe(output).video_size == (160, 120)
    with _read_rgb_frame(output) as image:
        assert image.getpixel((80, 60))[1] > 160
        edge = image.getpixel((10, 60))
        if mode == "pad-black":
            assert max(edge) < 5
        elif mode == "pad-white":
            assert min(edge) > 245
        else:
            assert edge[1] > 160
        top = image.getpixel((80, 10))
        assert (top[1] > 160) if mode == "crop" else (top[0] > 240)


@pytest.mark.parametrize("mode", ("pad-black", "pad-white", "crop", "stretch"))
def test_video_frame_modes_keep_exact_size_and_expected_pixels(media_samples, tmp_path, mode):
    ffmpeg = str(media_tool("ffmpeg"))
    source = tmp_path / "Dikey.mp4"
    subprocess.run([
        ffmpeg, "-v", "error", "-f", "lavfi", "-i", "color=green:s=80x120:r=10:d=1",
        "-vf", "drawbox=0:0:80:20:red:t=fill,drawbox=0:100:80:20:blue:t=fill",
        "-c:v", "libx264", str(source),
    ], check=True)
    options = MediaOptions("trim", "mp4", tmp_path / "output", start=.2, end=.8,
                           encoding=EncodingOptions(size=(160, 120), frame_mode=mode))
    output, = process_media([source], options)
    stream, = _inspect_media(output)["streams"]
    assert (stream["width"], stream["height"], stream["sample_aspect_ratio"]) == (160, 120, "1:1")
    assert probe(output).duration == pytest.approx(.6, abs=.03)
    with _read_rgb_frame(output, .3) as image:
        assert image.getpixel((80, 60))[1] > 110
        edge = image.getpixel((10, 60))
        if mode == "pad-black":
            assert max(edge) < 5
        elif mode == "pad-white":
            assert min(edge) > 245
        else:
            assert edge[1] > 110
        top = image.getpixel((80, 10))
        assert (top[1] > 110) if mode == "crop" else (top[0] > 240)


def test_watermark_is_rendered_in_selected_corner(black_clip, tmp_path):
    logo = tmp_path / "Logo %' ç.png"
    with Image.new("RGBA", (20, 20), (0, 255, 0, 255)) as image:
        image.save(logo)
    options = WatermarkOptions(logo, position="top-right", width_percent=25, opacity=75, inset=6)
    (output,) = process_media([black_clip], MediaOptions("watermark", "mp4", tmp_path / "Çıktı %'", watermark=options))
    with _read_rgb_frame(output) as image:
        assert image.getpixel((133, 25))[1] > 130
        assert max(image.getpixel((15, 25))) < 5


def test_video_color_controls_edit_pixels_in_trimmed_output(media_samples, tmp_path):
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication

    from formatlas.media_window import MediaWindow

    ffmpeg = str(media_tool("ffmpeg"))
    source = tmp_path / "Renk.mp4"
    subprocess.run([
        ffmpeg, "-v", "error", "-f", "lavfi", "-i", "color=0x803020:s=160x120:r=20:d=1",
        "-c:v", "libx264", str(source),
    ], check=True)
    app = QApplication.instance() or QApplication([])
    settings = QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    window = MediaWindow(None, profile_settings=settings)
    window.output_dir = tmp_path / "output"
    window.operation.setCurrentIndex(window.operation.findData("trim"))
    window.format.setCurrentIndex(window.format.findData("mp4"))
    window.add_paths([source])
    window.start_time.setValue(.1)
    window.end_time.setValue(.7)
    window.edits_toggle.setChecked(True)
    panel = window.edits_panel
    panel.color_toggle.setChecked(True)
    panel.color_style.setCurrentIndex(panel.color_style.findData("grayscale"))
    panel.brightness.setValue(14)
    panel.contrast.setValue(110)
    panel.gamma.setValue(1.2)
    panel.sharpness.setValue(25)

    try:
        assert not panel.saturation.isEnabled()
        window.start()
        deadline = monotonic() + 12
        while window.worker is not None and monotonic() < deadline:
            app.processEvents()
            sleep(.005)
        assert window.worker is None and not window.errors, window.notice.text()
        converted, = window.outputs
        assert probe(converted).duration == pytest.approx(.6, abs=.035)
        with _read_rgb_frame(source) as before, _read_rgb_frame(converted) as after:
            original = before.getpixel((80, 60))
            processed = after.getpixel((80, 60))
            assert original[0] - original[1] > 65
            assert max(processed) - min(processed) <= 3
            assert processed[1] - original[1] > 30
    finally:
        if window.worker is not None:
            window.worker.requestInterruption()
            window.worker.wait(5000)
            app.processEvents()
        window.close()


def test_video_color_adjustments_preserve_ten_bit_filter_format(media_samples):
    options = VideoColorOptions(brightness=.1, contrast=1.1, gamma=1.2, saturation=.85, sharpness=.25)
    output = subprocess.run([
        str(media_tool("ffmpeg")), "-hide_banner", "-f", "lavfi", "-i", "testsrc2=s=160x120,format=yuv420p10le",
        "-vf", ",".join([*options.filters(), "showinfo"]), "-frames:v", "1", "-f", "null", "-",
    ], check=True, capture_output=True)
    assert b"fmt:yuv420p10le" in output.stderr


def test_watermark_dragged_in_preview_is_written_at_that_position(black_clip, tmp_path):
    from PySide6.QtCore import QPoint, QPointF, QSettings, QTimer, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    from formatlas.media_window import MediaWindow

    logo = tmp_path / "Yeşil logo.png"
    Image.new("RGBA", (20, 10), (0, 255, 0, 255)).save(logo)
    app = QApplication.instance() or QApplication([])
    settings = QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    window = MediaWindow(None, profile_settings=settings)
    window.output_dir = tmp_path / "çıktı"
    window.operation.setCurrentIndex(window.operation.findData("watermark"))
    window.format.setCurrentIndex(window.format.findData("mp4"))
    window.add_paths([black_clip])
    window.files.setCurrentRow(0)
    window.logo_path.setText(str(logo))
    window.watermark_width.setValue(25)
    window.watermark_opacity.setValue(75)
    deadline = monotonic() + 6

    def drag_logo():
        dialog = app.activeModalWidget()
        if dialog is None:
            return
        canvas = dialog.canvas
        if not canvas.selection_valid():
            if monotonic() < deadline:
                QTimer.singleShot(15, drag_logo)
            else:
                dialog.reject()
            return
        bounds = canvas.image_bounds()

        def position(point):
            return QPoint(round(bounds.x() + point.x() / 160 * bounds.width()),
                          round(bounds.y() + point.y() / 120 * bounds.height()))

        center = canvas.frame_logo().center()
        moved = QPointF(50, 74)
        QTest.mousePress(canvas, Qt.MouseButton.LeftButton, pos=position(center))
        QTest.mouseMove(canvas, position(moved))
        QTest.mouseRelease(canvas, Qt.MouseButton.LeftButton, pos=position(moved))
        dialog.apply_preview_button.click()

    try:
        QTimer.singleShot(0, drag_logo)
        window.pick_logo.click()
        assert window.watermark_position.currentData() == "custom"
        assert window.watermark_options().offset == pytest.approx((.25, .64), abs=.004)
        window.start()
        deadline = monotonic() + 12
        while window.worker is not None and monotonic() < deadline:
            app.processEvents()
            sleep(.005)
        assert window.worker is None and not window.errors, window.notice.text()
        marked, = window.outputs
        with _read_rgb_frame(marked) as image:
            assert image.getpixel((50, 74))[1] > 130
            assert max(image.getpixel((128, 98))) < 5
            assert max(image.getpixel((24, 74))) < 5
    finally:
        if window.worker is not None:
            window.worker.requestInterruption()
            window.worker.wait(5000)
            app.processEvents()
        window.close()


@pytest.mark.parametrize("operation", ["delogo", "blur"])
def test_area_effects_change_two_regions_only_during_the_selected_interval(media_samples, tmp_path, operation):
    source = tmp_path / "İki simge.mp4"
    subprocess.run([
        str(media_tool("ffmpeg")), "-v", "error", "-f", "lavfi", "-i", "color=gray:s=160x120:r=20:d=2",
        "-vf", "drawbox=x=22:y=22:w=16:h=16:color=red:t=fill,drawbox=x=98:y=44:w=16:h=16:color=blue:t=fill",
        "-c:v", "libx264", str(source),
    ], check=True)
    options = MediaOptions(operation, "mp4", tmp_path / "output", start=.5, end=1.5,
                           region=(18, 18, 24, 24), additional_regions=((94, 40, 24, 24),))
    output, = process_media([source], options)
    assert probe(output).duration == pytest.approx(2, abs=.04)
    for time in (.2, 1.7):
        with _read_rgb_frame(output, time) as frame:
            assert frame.getpixel((30, 30))[0] > 240 and frame.getpixel((105, 53))[2] > 240
    with _read_rgb_frame(output, .8) as frame:
        left, right = frame.getpixel((30, 30)), frame.getpixel((105, 53))
        assert max(left) - min(left) < 110 and max(right) - min(right) < 110
        assert all(abs(channel - 128) < 8 for channel in frame.getpixel((65, 70)))


def test_burned_subtitles_use_selected_font_and_outline_colors(black_clip, tmp_path):
    script = tmp_path / "Renk.srt"
    script.write_text("1\n00:00:00,000 --> 00:00:00,800\nRenk\n", encoding="utf-8")
    subtitle = SubtitleOptions(script, font_size=48, color="#00ff00", outline_color="#ff0000", outline_size=6)
    output, = process_media([black_clip], MediaOptions("subtitles", "mp4", tmp_path / "output", subtitle=subtitle))
    with _read_rgb_frame(output) as frame:
        pixels = frame.get_flattened_data()
    assert sum(g > 135 and g - r > 45 and g - b > 45 for r, g, b in pixels) > 20
    assert sum(r > 135 and r - g > 45 and r - b > 45 for r, g, b in pixels) > 20


def test_external_subtitle_is_selectable_and_can_then_be_burned_from_source(black_clip, tmp_path):
    subtitle = tmp_path / "Altyazı %' ç.srt"
    subtitle.write_bytes("1\n00:00:00,200 --> 00:00:00,900\nIşık Çalışması\n".encode("cp1254"))
    output = tmp_path / "Çıktı %'"
    (selectable,) = process_media(
        [black_clip], MediaOptions("subtitles", "mkv", output, subtitle=SubtitleOptions(subtitle, burn=False)),
    )
    decoded = subprocess.check_output([
        str(media_tool("ffmpeg")), "-v", "error", "-i", str(selectable), "-map", "0:s:0", "-f", "srt", "-",
    ])
    assert "Işık Çalışması" in decoded.decode("utf-8")
    (rendered,) = process_media(
        [selectable], MediaOptions("subtitles", "mp4", output, subtitle=SubtitleOptions(font_size=30)),
    )
    with _read_rgb_frame(rendered) as image:
        assert max(image.getextrema()[0]) > 120
