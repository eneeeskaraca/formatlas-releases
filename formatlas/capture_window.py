"""Screen recorder dialog."""

from pathlib import Path

from PySide6.QtCore import QElapsedTimer, QSettings, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from .capture import CAPTURE_RATES, microphone_names, record_screen
from .i18n import tr
from .media import MediaError
from .output_preferences import default_output_directory
from .ui import workspace_title


class CaptureThread(QThread):
    recording = Signal()
    saved = Signal(object)
    error = Signal(str)

    def __init__(self, destination, fps, cursor, microphone):
        super().__init__()
        self.destination = destination
        self.fps = fps
        self.cursor = cursor
        self.microphone = microphone

    def run(self):
        try:
            output = record_screen(
                self.destination, self.fps, self.cursor, self.microphone,
                stop=self.isInterruptionRequested, started=self.recording.emit,
            )
        except (MediaError, OSError) as error:
            self.error.emit(str(error))
        else:
            self.saved.emit(output)


class CaptureWindow(QDialog):
    def __init__(self, parent, *, output_settings: QSettings | None = None):
        super().__init__(parent)
        self.setWindowTitle(tr("Formatlas · Ekran kaydı"))
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.resize(515, 270)
        self.worker = None
        self.output = None
        self.close_when_done = False
        self.destination: Path | None = None
        self.output_settings = output_settings

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)
        layout.addWidget(workspace_title(tr("Ekran kaydı")))
        self.settings = QWidget()
        form = QFormLayout(self.settings)
        form.setContentsMargins(0, 0, 0, 0)
        self.rate = QComboBox()
        for rate in CAPTURE_RATES:
            self.rate.addItem(f"{rate} FPS", rate)
        self.rate.setCurrentIndex(self.rate.findData(30))
        form.addRow(tr("Kare hızı"), self.rate)
        self.mic = QComboBox()
        self.mic.addItem(tr("Mikrofon kapalı"), None)
        scan = QPushButton(tr("Yenile"))
        scan.clicked.connect(self.scan_devices)
        microphones = QHBoxLayout()
        microphones.addWidget(self.mic, 1)
        microphones.addWidget(scan)
        form.addRow(tr("Mikrofon"), microphones)
        self.cursor = QCheckBox(tr("Fare imlecini göster"))
        self.cursor.setChecked(True)
        form.addRow("", self.cursor)
        self.location = QLabel()
        self.location.setWordWrap(True)
        self.location.setTextFormat(Qt.TextFormat.PlainText)
        location = QHBoxLayout()
        location.addWidget(self.location, 1)
        folder = QPushButton(tr("Seç"))
        folder.clicked.connect(self.choose_output)
        location.addWidget(folder)
        form.addRow(tr("Kayıt klasörü"), location)
        layout.addWidget(self.settings)
        self.status = QLabel(tr("Tüm masaüstü MP4 olarak kaydedilir."))
        self.status.setObjectName("notice")
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.status)
        actions = QHBoxLayout()
        self.open_button = QPushButton(tr("Kayıt klasörünü aç"))
        self.open_button.clicked.connect(self.open_output)
        self.open_button.hide()
        actions.addWidget(self.open_button)
        actions.addStretch()
        self.stop_button = QPushButton(tr("Durdur ve kaydet"))
        self.stop_button.clicked.connect(self.stop_recording)
        self.stop_button.hide()
        actions.addWidget(self.stop_button)
        self.start_button = QPushButton(tr("Kaydı başlat"))
        self.start_button.setObjectName("convert")
        self.start_button.clicked.connect(self.start)
        actions.addWidget(self.start_button)
        layout.addLayout(actions)

        self.elapsed = QElapsedTimer()
        self.timer = QTimer(self)
        self.timer.setInterval(250)
        self.timer.timeout.connect(self.update_clock)
        self.refresh_output_location()

    def scan_devices(self):
        try:
            names = microphone_names()
        except MediaError as error:
            self.status.setText(str(error))
            return
        previous = self.mic.currentData()
        self.mic.clear()
        self.mic.addItem(tr("Mikrofon kapalı"), None)
        for name in names:
            self.mic.addItem(name, name)
        if previous in names:
            self.mic.setCurrentIndex(self.mic.findData(previous))
        self.status.setText(tr("Mikrofon listesi güncellendi.") if names else tr("Kullanılabilir mikrofon bulunamadı."))

    @property
    def output_directory(self) -> Path:
        return self.destination or default_output_directory(self.output_settings) or Path.home() / "Videos" / "Formatlas"

    def refresh_output_location(self):
        self.location.setText(str(self.output_directory))

    def choose_output(self):
        path = QFileDialog.getExistingDirectory(self, tr("Kayıt klasörü"), str(self.output_directory))
        if path:
            self.destination = Path(path)
            self.refresh_output_location()

    def start(self):
        if self.worker:
            return
        self.output = None
        self.open_button.hide()
        self.settings.setEnabled(False)
        self.start_button.hide()
        self.stop_button.setEnabled(True)
        self.stop_button.show()
        self.status.setText(tr("Kayıt başlatılıyor…"))
        self.worker = CaptureThread(self.output_directory, self.rate.currentData(), self.cursor.isChecked(), self.mic.currentData())
        self.worker.recording.connect(self._started)
        self.worker.saved.connect(self._saved)
        self.worker.error.connect(self.status.setText)
        self.worker.finished.connect(self._finished)
        self.worker.start()

    def _started(self):
        if self.worker and not self.worker.isInterruptionRequested():
            self.elapsed.start()
            self.timer.start()
            self.update_clock()

    def update_clock(self):
        seconds = self.elapsed.elapsed() // 1000
        elapsed = f"{seconds // 3600:02d}:{seconds // 60 % 60:02d}:{seconds % 60:02d}"
        self.status.setText(tr("Kayıt sürüyor  ·  {elapsed}", elapsed=elapsed))

    def stop_recording(self):
        if self.worker:
            self.timer.stop()
            self.stop_button.setEnabled(False)
            self.status.setText(tr("Kayıt tamamlanıyor…"))
            self.worker.requestInterruption()

    def _saved(self, output):
        self.output = output
        self.status.setText(tr("Kaydedildi: {name}", name=output.name))

    def _finished(self):
        self.timer.stop()
        self.worker.deleteLater()
        self.worker = None
        self.settings.setEnabled(True)
        self.start_button.show()
        self.stop_button.hide()
        self.open_button.setVisible(self.output is not None)
        if self.close_when_done:
            super().reject()

    def open_output(self):
        if self.output:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.output.parent)))

    def reject(self):
        if self.worker:
            self.close_when_done = True
            self.stop_recording()
        else:
            super().reject()

    def closeEvent(self, event):
        if self.worker:
            self.close_when_done = True
            self.stop_recording()
            event.ignore()
        else:
            super().closeEvent(event)
