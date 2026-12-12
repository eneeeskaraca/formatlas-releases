import functools
import subprocess
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest

from formatlas.download import DownloadError, DownloadOptions, DownloadStopped, download_video
from formatlas.media import MediaError, media_tool, probe


class _SilentHandler(SimpleHTTPRequestHandler):
    def log_message(self, *_args):
        pass


@pytest.fixture(scope="module")
def video_url(tmp_path_factory):
    try:
        ffmpeg = media_tool("ffmpeg")
        media_tool("ffprobe")
    except MediaError as error:
        pytest.skip(str(error))
    root = tmp_path_factory.mktemp("web-video")
    subprocess.run([
        str(ffmpeg), "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=size=160x120:rate=15",
        "-f", "lavfi", "-i", "sine=frequency=440", "-t", "1", "-c:v", "libx264", "-c:a", "aac", str(root / "demo.mp4"),
    ], check=True)
    handler = functools.partial(_SilentHandler, directory=root)
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/demo.mp4"
        finally:
            server.shutdown()
            thread.join()


def test_download_and_convert_original_or_mp3(video_url, tmp_path):
    output_dir = tmp_path / "Çıktı %50"
    output_dir.mkdir()
    existing = output_dir / "demo.mp4"
    existing.write_bytes(b"preserve")
    output = download_video(DownloadOptions(video_url, output_dir, max_height=720))
    assert output.name == "demo (1).mp4"
    assert existing.read_bytes() == b"preserve"
    assert probe(output).video_size == (160, 120)
    audio = download_video(DownloadOptions(video_url, output_dir, audio_only=True))
    info = probe(audio)
    assert audio.suffix == ".mp3"
    assert info.has_audio and info.video_size is None
    assert sorted(output_dir.iterdir()) == sorted((existing, output, audio))


def test_download_can_cancel_partway_without_publishing(video_url, tmp_path):
    processed = []
    with pytest.raises(DownloadStopped):
        download_video(DownloadOptions(video_url, tmp_path), progress=processed.append, cancelled=lambda: any(p > 0 for p in processed))
    assert not list(tmp_path.iterdir())


def test_download_uses_destination_containing_literal_environment_markers(video_url, tmp_path, monkeypatch):
    monkeypatch.setenv("FORMATLAS_TEST_DIR", "expanded")
    destination = tmp_path / "Ücret $10 %FORMATLAS_TEST_DIR% $FORMATLAS_TEST_DIR"
    output = download_video(DownloadOptions(video_url, destination))

    assert output == destination / "demo.mp4"
    assert probe(output).video_size == (160, 120)
    assert list(tmp_path.iterdir()) == [destination]
    assert list(destination.iterdir()) == [output]


def test_download_window_starts_and_finishes_download(video_url, tmp_path):
    from PySide6.QtCore import QEventLoop, QTimer
    from PySide6.QtWidgets import QApplication
    from formatlas.download_window import DownloadWindow

    app = QApplication.instance() or QApplication([])
    window = DownloadWindow(None)
    window.destination = tmp_path
    window.url.setText(video_url)
    window.show()
    window.start_button.click()
    try:
        loop = QEventLoop()
        window.worker.finished.connect(loop.quit)
        timeout = QTimer()
        timeout.setSingleShot(True)
        timeout.timeout.connect(loop.quit)
        timeout.start(8000)
        loop.exec()
        assert window.worker is None
        assert window.output and window.output.is_file(), window.status.text()
        assert not window.open_button.isHidden()
    finally:
        if window.worker:
            window.cancel()
            window.worker.wait(10000)
        window.close()
        app.processEvents()


@pytest.mark.parametrize("url", ["file://C:/video.mp4", "example.net", "https://test:pw@example.net/video", "https://example.net:no/video"])
def test_download_rejects_invalid_input(url, tmp_path):
    with pytest.raises(DownloadError):
        DownloadOptions(url, tmp_path)
