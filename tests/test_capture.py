from time import monotonic

import pytest

from formatlas import capture
from formatlas.media import MediaError, media_tool, probe


def test_stop_screen_recording_finalizes_mp4(tmp_path, monkeypatch):
    try:
        media_tool("ffmpeg")
        media_tool("ffprobe")
    except MediaError as error:
        pytest.skip(str(error))
    monkeypatch.setattr(
        capture, "_desktop_input",
        lambda rate, _cursor: ["-re", "-f", "lavfi", "-i", f"testsrc2=size=160x120:rate={rate}"],
    )
    recording_started = []
    output = capture.record_screen(
        tmp_path, 30, True, None,
        started=lambda: recording_started.append(monotonic()),
        stop=lambda: bool(recording_started and monotonic() - recording_started[0] >= 1.3),
    )
    info = probe(output)
    assert output.suffix == ".mp4"
    assert info.video_size == (160, 120)
    assert info.duration > 0.5
    assert list(tmp_path.iterdir()) == [output]
