"""Local video and audio preview with frame stepping and clip markers."""

from pathlib import Path

from PySide6.QtCore import QLocale, QSettings, QSignalBlocker, Qt, QUrl, Signal
from PySide6.QtMultimedia import QAudioOutput, QMediaMetaData, QMediaPlayer, QVideoSink
from PySide6.QtMultimediaWidgets import QVideoWidget
from PySide6.QtWidgets import QComboBox, QDialog, QFileDialog, QHBoxLayout, QSlider, QVBoxLayout

from .app import button, label
from .i18n import tr
from .media import MEDIA_INPUTS, MediaError, _input_flags, play_media
from .output_preferences import default_output_directory
from .region_canvas import VideoCanvas


def _time(milliseconds: int) -> str:
    minutes, seconds = divmod(milliseconds // 1000, 60)
    hours, minutes = divmod(minutes, 60)
    prefix = f"{hours}:" if hours else ""
    return f"{prefix}{minutes:02d}:{seconds:02d}.{milliseconds % 1000:03d}"


def _track_title(track: QMediaMetaData, kind: str, index: int) -> str:
    metadata = QMediaMetaData.Key
    title = track.value(metadata.Title)
    language = track.value(metadata.Language)
    display = QLocale(language).nativeLanguageName() if isinstance(language, QLocale.Language) else ""
    return " · ".join(part for part in (tr("{kind} {number}", kind=kind, number=index + 1), title, display) if part)


class PlayerWindow(QDialog):
    start_marked = Signal(float)
    end_marked = Signal(float)

    def __init__(
        self, parent, source: Path | None = None, *, mark_range: bool = False,
        canvas: VideoCanvas | None = None, output_settings: QSettings | None = None,
    ):
        super().__init__(parent)
        self.output_settings = output_settings
        self.setWindowTitle(
            tr("Formatlas · {title}", title=tr(canvas.title))
            if canvas is not None else tr("Formatlas · Oynatıcı")
        )
        self.setObjectName("root")
        self.resize(880, 600)
        self.setMinimumSize(690, 350)
        self.setAcceptDrops(not mark_range and canvas is None)
        self.source: Path | None = None
        self.mark_range = mark_range

        self.player = QMediaPlayer(self)
        self.sound = QAudioOutput(self)
        self.sound.setVolume(0.75)
        self.player.setAudioOutput(self.sound)
        self.canvas = canvas
        if canvas is None:
            self.video = QVideoWidget()
            self.player.setVideoOutput(self.video)
            self.sink = self.video.videoSink()
        else:
            self.video = canvas
            self.sink = QVideoSink(self)
            self.player.setVideoSink(self.sink)
            self.sink.videoFrameChanged.connect(self.display_preview_frame)
            canvas.drag_started.connect(self.player.pause)
            self._await_preview_frame = True
        self.video.setMinimumHeight(210)

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        toolbar = QHBoxLayout()
        self.file_label = label(tr("Dosya seçin"), "section", wrap=True)
        toolbar.addWidget(self.file_label, 1)
        if not mark_range and canvas is None:
            toolbar.addWidget(button(tr("Dosya aç"), self.choose_file, "add"))
        root.addLayout(toolbar)
        root.addWidget(self.video, 1)

        self.timeline = QSlider(Qt.Orientation.Horizontal)
        self.timeline.setAccessibleName(tr("Oynatma konumu"))
        self.timeline.setRange(0, 0)
        self.timeline.valueChanged.connect(self.seek_from_slider)
        self.timeline.sliderReleased.connect(lambda: self.player.setPosition(self.timeline.value()))
        root.addWidget(self.timeline)
        playback = QHBoxLayout()
        self.play_toggle = button(tr("Oynat"), self.toggle_play, "convert")
        self.play_toggle.setShortcut("Space")
        playback.addWidget(self.play_toggle)
        self.previous_frame = button(tr("Önceki kare"), lambda: self.step_frame(False))
        self.next_frame = button(tr("Sonraki kare"), lambda: self.step_frame(True))
        playback.addWidget(self.previous_frame)
        playback.addWidget(self.next_frame)
        self.clock = label("00:00.000 / 00:00.000", "small")
        playback.addWidget(self.clock)
        playback.addStretch()
        self.speed = QComboBox()
        self.speed.setAccessibleName(tr("Oynatma hızı"))
        for rate in (0.5, 0.75, 1.0, 1.25, 1.5, 2.0):
            self.speed.addItem(f"{rate:g}×", rate)
        self.speed.setCurrentIndex(2)
        self.speed.currentIndexChanged.connect(lambda: self.player.setPlaybackRate(self.speed.currentData()))
        playback.addWidget(self.speed)
        volume = QSlider(Qt.Orientation.Horizontal)
        volume.setAccessibleName(tr("Ses seviyesi"))
        volume.setToolTip(tr("Ses seviyesi"))
        volume.setRange(0, 100)
        volume.setValue(75)
        volume.setMaximumWidth(100)
        volume.valueChanged.connect(lambda level: self.sound.setVolume(level / 100))
        playback.addWidget(volume)
        root.addLayout(playback)

        actions = QHBoxLayout()
        self.audio = QComboBox()
        self.audio.setAccessibleName(tr("Oynatılacak ses parçası"))
        self.audio.currentIndexChanged.connect(lambda: self.select_track(self.audio, self.player.setActiveAudioTrack))
        actions.addWidget(self.audio)
        self.subtitles = QComboBox()
        self.subtitles.setAccessibleName(tr("Gösterilecek altyazı"))
        self.subtitles.currentIndexChanged.connect(lambda: self.select_track(self.subtitles, self.player.setActiveSubtitleTrack))
        actions.addWidget(self.subtitles)
        actions.addStretch()
        self.save = button(tr("Kareyi kaydet"), self.save_frame)
        actions.addWidget(self.save)
        root.addLayout(actions)

        if mark_range:
            markers = QHBoxLayout()
            markers.addStretch()
            self.start_button = button(tr("Başlangıç olarak al"), lambda: self.start_marked.emit(self.current_time()))
            self.end_button = button(tr("Bitiş olarak al"), lambda: self.end_marked.emit(self.current_time(end=True)))
            markers.addWidget(self.start_button)
            markers.addWidget(self.end_button)
            root.addLayout(markers)
        if canvas is not None:
            preview_actions = QHBoxLayout()
            preview_actions.addWidget(label(tr(canvas.instruction), "small", wrap=True), 1)
            preview_actions.addWidget(button(tr("Vazgeç"), self.reject, "textButton"))
            self.apply_preview_button = button(tr(canvas.apply_label), self.accept, "add")
            self.apply_preview_button.setEnabled(False)
            preview_actions.addWidget(self.apply_preview_button)
            canvas.selection_changed.connect(
                lambda: self.apply_preview_button.setEnabled(canvas.selection_valid())
            )
            root.addLayout(preview_actions)
        self.status = label("", "notice", wrap=True)
        root.addWidget(self.status)
        fallback = QHBoxLayout()
        fallback.addStretch()
        self.external = button(tr("Harici oynatıcıda aç"), self.open_external, "textButton")
        self.external.hide()
        fallback.addWidget(self.external)
        root.addLayout(fallback)

        self.player.positionChanged.connect(self.update_time)
        self.player.durationChanged.connect(self.update_duration)
        self.player.mediaStatusChanged.connect(self.refresh)
        self.player.playbackStateChanged.connect(self.refresh)
        self.player.seekableChanged.connect(self.refresh)
        self.player.hasVideoChanged.connect(self.refresh)
        self.player.tracksChanged.connect(self.update_tracks)
        self.player.activeTracksChanged.connect(self.update_tracks)
        self.player.errorOccurred.connect(self.playback_error)
        self.sink.videoFrameChanged.connect(self.refresh)
        self.update_tracks()
        self.refresh()
        if source is not None:
            self.load(source)

    def choose_file(self):
        extensions = " ".join(f"*.{extension}" for extension in sorted(MEDIA_INPUTS))
        name, _ = QFileDialog.getOpenFileName(
            self, tr("Video veya ses dosyası açın"), "", tr("Medya ({extensions})", extensions=extensions),
        )
        if name:
            self.load(Path(name))

    def load(self, source: Path, *, autoplay: bool = True):
        source = source.expanduser().resolve()
        self.status.show()
        if not source.is_file() or source.suffix.lower().lstrip(".") not in MEDIA_INPUTS:
            self.status.setText(tr("Oynatılabilir bir video veya ses dosyası seçin."))
            return
        try:
            _input_flags(source)
        except MediaError as error:
            self.status.setText(str(error))
            return
        self.source = source
        self.file_label.setText(source.name)
        self.file_label.setToolTip(str(source))
        self.status.hide()
        self.external.hide()
        self.player.setSource(QUrl.fromLocalFile(str(source)))
        if autoplay:
            self.player.play()

    def playback_error(self, _error, description: str):
        self.status.setText(tr("Dosya oynatılamadı. {description}", description=description))
        self.status.show()
        self.external.setVisible(self.source is not None)
        self.refresh()

    def open_external(self):
        if self.source is not None:
            try:
                play_media(self.source)
            except (MediaError, OSError) as error:
                self.status.setText(str(error))

    @staticmethod
    def select_track(control, setter):
        track = control.currentData()
        if track is not None:
            setter(track)

    def update_tracks(self):
        audio, subtitles = self.player.audioTracks(), self.player.subtitleTracks()
        with QSignalBlocker(self.audio), QSignalBlocker(self.subtitles):
            self.audio.clear()
            for index, track in enumerate(audio):
                self.audio.addItem(_track_title(track, tr("Ses"), index), index)
            self.audio.setCurrentIndex(self.audio.findData(self.player.activeAudioTrack()))
            self.subtitles.clear()
            self.subtitles.addItem(tr("Altyazı kapalı"), -1)
            for index, track in enumerate(subtitles):
                self.subtitles.addItem(_track_title(track, tr("Altyazı"), index), index)
            self.subtitles.setCurrentIndex(self.subtitles.findData(self.player.activeSubtitleTrack()))
        self.audio.setVisible(len(audio) > 1)
        self.subtitles.setVisible(bool(subtitles))

    def update_duration(self, duration: int):
        with QSignalBlocker(self.timeline):
            self.timeline.setMaximum(duration)
        self.update_time(self.player.position())
        self.refresh()

    def update_time(self, position: int):
        if self.timeline.isSliderDown():
            return
        with QSignalBlocker(self.timeline):
            self.timeline.setValue(position)
        self.clock.setText(f"{_time(position)} / {_time(self.player.duration())}")

    def seek_from_slider(self, position: int):
        self.clock.setText(f"{_time(position)} / {_time(self.player.duration())}")
        if not self.timeline.isSliderDown():
            self.player.setPosition(position)

    def refresh(self, *_):
        state = self.player.mediaStatus()
        loading = state == QMediaPlayer.MediaStatus.LoadingMedia
        ready = state not in (QMediaPlayer.MediaStatus.NoMedia, QMediaPlayer.MediaStatus.InvalidMedia) and not loading
        has_video = self.player.hasVideo()
        self.video.setVisible(has_video or loading or self.canvas is not None)
        self.play_toggle.setEnabled(ready)
        self.play_toggle.setText(tr("Duraklat") if self.player.isPlaying() else tr("Oynat"))
        self.timeline.setEnabled(ready and self.player.isSeekable())
        self.speed.setEnabled(ready)
        frame_ready = ready and has_video and self.sink.videoFrame().isValid()
        self.save.setVisible(has_video)
        self.save.setEnabled(frame_ready)
        for control in (self.previous_frame, self.next_frame):
            control.setVisible(has_video)
            control.setEnabled(frame_ready and self.player.isSeekable())
        if self.mark_range:
            self.start_button.setEnabled(ready)
            self.end_button.setEnabled(ready)

    def display_preview_frame(self, frame):
        if not frame.isValid():
            return
        self.canvas.display_frame(frame)
        if self._await_preview_frame and not self.canvas.image.isNull():
            self._await_preview_frame = False
            self.player.pause()

    def toggle_play(self):
        if self.player.isPlaying():
            self.player.pause()
        else:
            if self.player.mediaStatus() == QMediaPlayer.MediaStatus.EndOfMedia:
                self.player.setPosition(0)
            self.player.play()

    def step_frame(self, forward: bool):
        frame = self.sink.videoFrame()
        if not frame.isValid() or not self.player.isSeekable():
            return
        # The backend can display the frame ending at the seek time. Cross the boundary by 1 ms.
        boundary = frame.endTime() if forward else frame.startTime()
        if boundary < 0:
            return
        target = (boundary // 1000) + (1 if forward else -1)
        self.player.pause()
        self.player.setPosition(max(0, min(target, self.player.duration() - 1)))

    def current_time(self, *, end: bool = False) -> float:
        frame = self.sink.videoFrame()
        if frame.isValid():
            timestamp = frame.endTime() if end else frame.startTime()
            if timestamp >= 0:
                return timestamp / 1_000_000
        return self.player.position() / 1000

    def save_frame(self):
        frame = self.sink.videoFrame()
        if self.source is None or not frame.isValid():
            return
        image = frame.toImage()
        folder = default_output_directory(self.output_settings)
        directory = folder if folder is not None and folder.is_dir() else self.source.parent
        dialog = QFileDialog(self, tr("Kareyi kaydet"), str(directory), "PNG (*.png)")
        dialog.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
        dialog.setDefaultSuffix("png")
        dialog.selectFile(tr("{stem}-kare.png", stem=self.source.stem))
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        output = Path(dialog.selectedFiles()[0])
        if output.suffix.lower() != ".png":
            self.status.setText(tr("Kare için .png uzantılı bir dosya adı kullanın."))
        else:
            saved = not image.isNull() and image.save(str(output), "PNG")
            self.status.setText(tr("Kare kaydedildi.") if saved else tr("Kare seçilen konuma kaydedilemedi."))
        self.status.show()

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls() and any(url.isLocalFile() for url in event.mimeData().urls()):
            event.acceptProposedAction()

    def dropEvent(self, event):
        local = next((url for url in event.mimeData().urls() if url.isLocalFile()), None)
        if local is not None:
            self.load(Path(local.toLocalFile()))
            event.acceptProposedAction()

    def retranslate_ui(self):
        self.update_tracks()

    def done(self, result):
        self.player.stop()
        self.player.setSource(QUrl())
        super().done(result)
