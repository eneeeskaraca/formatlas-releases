"""Desktop controls for downloading a video link."""

from pathlib import Path

from PySide6.QtCore import QSettings, QStandardPaths, Qt, QThread, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QComboBox, QDialog, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QProgressBar,
    QPushButton, QVBoxLayout, QWidget,
)

from .ui import workspace_title

from .download import VIDEO_HEIGHTS, DownloadError, DownloadOptions, DownloadStopped, download_video
from .i18n import tr
from .media import MediaError
from .output_preferences import default_output_directory


class DownloadThread(QThread):
    progress = Signal(int)
    status = Signal(str)
    saved = Signal(object)

    def __init__(self, options):
        super().__init__()
        self.options = options

    def run(self):
        try:
            output = download_video(
                self.options, progress=self.progress.emit, status=self.status.emit,
                cancelled=self.isInterruptionRequested,
            )
        except DownloadStopped:
            self.status.emit(tr("İndirme durduruldu."))
        except (DownloadError, MediaError, OSError) as error:
            self.status.emit(str(error))
        else:
            self.saved.emit(output)


class DownloadWindow(QDialog):
    def __init__(self, parent, *, output_settings: QSettings | None = None):
        super().__init__(parent)
        self.setWindowTitle(tr("Formatlas · Video indir"))
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.resize(600, 285)
        downloads = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DownloadLocation)
        self.default_destination = (Path(downloads) if downloads else Path.home() / "Downloads") / "Formatlas"
        self.destination: Path | None = None
        self.output_settings = output_settings
        self.worker = None
        self.output = None
        self.close_when_done = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 20)
        layout.setSpacing(12)
        layout.addWidget(workspace_title(tr("Video indir")))
        self.settings = QWidget()
        form = QFormLayout(self.settings)
        form.setContentsMargins(0, 0, 0, 0)
        self.url = QLineEdit()
        self.url.setObjectName("outputField")
        self.url.setPlaceholderText("https://")
        self.url.returnPressed.connect(self.start)
        form.addRow(tr("Video bağlantısı"), self.url)
        self.kind = QComboBox()
        self.kind.addItem(tr("Video"), False)
        self.kind.addItem(tr("Yalnızca ses (MP3)"), True)
        self.kind.currentIndexChanged.connect(self.update_options)
        form.addRow(tr("Çıktı"), self.kind)
        self.quality = QComboBox()
        for height in VIDEO_HEIGHTS:
            self.quality.addItem(tr("En fazla {height}p", height=height) if height else tr("En yüksek kalite"), height)
        form.addRow(tr("Çözünürlük"), self.quality)
        self.location = QLabel()
        self.location.setTextFormat(Qt.TextFormat.PlainText)
        self.location.setWordWrap(True)
        location = QHBoxLayout()
        location.addWidget(self.location, 1)
        browse = QPushButton(tr("Seç"))
        browse.clicked.connect(self.choose_output)
        location.addWidget(browse)
        form.addRow(tr("Kayıt klasörü"), location)
        layout.addWidget(self.settings)

        self.progress = QProgressBar()
        self.progress.hide()
        layout.addWidget(self.progress)
        self.status = QLabel("")
        self.status.setObjectName("notice")
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.status)

        actions = QHBoxLayout()
        self.open_button = QPushButton(tr("Klasörü aç"))
        self.open_button.clicked.connect(self.open_output)
        self.open_button.hide()
        actions.addWidget(self.open_button)
        actions.addStretch()
        self.cancel_button = QPushButton(tr("Durdur"))
        self.cancel_button.clicked.connect(self.cancel)
        self.cancel_button.hide()
        actions.addWidget(self.cancel_button)
        self.start_button = QPushButton(tr("İndir"))
        self.start_button.setObjectName("convert")
        self.start_button.clicked.connect(self.start)
        actions.addWidget(self.start_button)
        layout.addLayout(actions)
        self.refresh_output_location()
        self.url.setFocus()

    def update_options(self):
        self.quality.setEnabled(not self.kind.currentData())

    @property
    def output_directory(self) -> Path:
        return self.destination or default_output_directory(self.output_settings) or self.default_destination

    def refresh_output_location(self):
        self.location.setText(str(self.output_directory))

    def choose_output(self):
        directory = QFileDialog.getExistingDirectory(self, tr("Kayıt klasörü"), str(self.output_directory))
        if directory:
            self.destination = Path(directory)
            self.refresh_output_location()

    def start(self):
        if self.worker:
            return
        audio = self.kind.currentData()
        try:
            options = DownloadOptions(self.url.text(), self.output_directory, audio, None if audio else self.quality.currentData())
        except DownloadError as error:
            self.status.setText(str(error))
            return
        self.output = None
        self.open_button.hide()
        self.settings.setEnabled(False)
        self.start_button.hide()
        self.cancel_button.setEnabled(True)
        self.cancel_button.show()
        self.progress.setRange(0, 0)
        self.progress.show()
        self.status.setText(tr("Bağlantı kontrol ediliyor…"))
        self.worker = DownloadThread(options)
        self.worker.progress.connect(self.show_progress)
        self.worker.status.connect(self.update_status)
        self.worker.saved.connect(self.saved)
        self.worker.finished.connect(self._finished)
        self.worker.start()

    def show_progress(self, percent):
        if not self.worker.isInterruptionRequested():
            self.progress.setRange(0, 0 if percent < 0 else 100)
            self.progress.setValue(percent)

    def update_status(self, message):
        if not self.worker.isInterruptionRequested():
            self.status.setText(message)

    def saved(self, path):
        self.output = path
        self.status.setText(tr("Kaydedildi: {name}", name=path.name))

    def _finished(self):
        if self.worker.isInterruptionRequested() and self.output is None:
            self.status.setText(tr("İndirme durduruldu."))
        self.worker.deleteLater()
        self.worker = None
        self.settings.setEnabled(True)
        self.start_button.show()
        self.cancel_button.hide()
        self.progress.hide()
        self.open_button.setVisible(self.output is not None)
        if self.close_when_done:
            super().reject()

    def cancel(self):
        if self.worker:
            self.cancel_button.setEnabled(False)
            self.status.setText(tr("İndirme durduruluyor…"))
            self.worker.requestInterruption()

    def open_output(self):
        if self.output:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.output.parent)))

    def reject(self):
        if self.worker:
            self.close_when_done = True
            self.cancel()
        else:
            super().reject()

    def closeEvent(self, event):
        if self.worker:
            self.close_when_done = True
            self.cancel()
            event.ignore()
        else:
            super().closeEvent(event)
