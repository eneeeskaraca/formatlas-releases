"""Desktop controls for selecting and transferring a video or audio disc."""

from pathlib import Path

from PySide6.QtCore import QSettings, Qt, QThread, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QComboBox, QDialog, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QMenu,
    QProgressBar, QPushButton, QSpinBox, QVBoxLayout, QWidget,
)

from .i18n import N_, tr, trn
from .output_preferences import default_output_directory
from .ui import workspace_title

from .media import AUDIO_FORMATS, VIDEO_FORMATS, MediaCancelled, MediaError
from .optical import DISC_TYPES, DiscOptions, optical_drives, rip_disc


class DiscThread(QThread):
    progress = Signal(float)
    saved = Signal(object)
    failed = Signal(str)

    def __init__(self, options):
        super().__init__()
        self.options = options

    def run(self):
        try:
            output = rip_disc(self.options, progress=self.progress.emit, cancelled=self.isInterruptionRequested)
        except MediaCancelled:
            self.failed.emit(tr("Disk aktarımı durduruldu."))
        except (MediaError, OSError) as error:
            self.failed.emit(str(error))
        else:
            self.saved.emit(output)


class DiscWindow(QDialog):
    def __init__(self, parent, *, output_settings: QSettings | None = None):
        super().__init__(parent)
        self.setWindowTitle(tr("Formatlas · Disk aktar"))
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.resize(600, 318)
        self.worker = None
        self.output = []
        self.close_when_done = False
        self.destination: Path | None = None
        self.output_settings = output_settings

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 20)
        layout.setSpacing(12)
        layout.addWidget(workspace_title(tr("Disk aktar")))
        self.settings = QWidget()
        form = QFormLayout(self.settings)
        form.setContentsMargins(0, 0, 0, 0)
        self.kind = QComboBox()
        for value, name in DISC_TYPES.items():
            self.kind.addItem(tr(name), value)
        self.kind.currentIndexChanged.connect(self.update_type)
        form.addRow(tr("Disk türü"), self.kind)
        self.source = QLineEdit()
        self.source.setObjectName("outputField")
        self.source.setPlaceholderText(tr("Sürücü, disk klasörü veya imaj dosyası"))
        self.source.returnPressed.connect(self.start)
        source_row = QHBoxLayout()
        source_row.addWidget(self.source, 1)
        source_button = QPushButton(tr("Seç"))
        self.source_menu = QMenu(source_button)
        self.source_menu.aboutToShow.connect(self.populate_sources)
        source_button.setMenu(self.source_menu)
        source_row.addWidget(source_button)
        form.addRow(tr("Kaynak"), source_row)
        self.selection = QSpinBox()
        self.selection_label = QLabel("")
        form.addRow(self.selection_label, self.selection)
        self.format = QComboBox()
        form.addRow(tr("Çıktı"), self.format)
        self.location = QLabel()
        self.location.setTextFormat(Qt.TextFormat.PlainText)
        self.location.setWordWrap(True)
        location_row = QHBoxLayout()
        location_row.addWidget(self.location, 1)
        target_button = QPushButton(tr("Seç"))
        target_button.clicked.connect(self.choose_output)
        location_row.addWidget(target_button)
        form.addRow(tr("Kayıt klasörü"), location_row)
        layout.addWidget(self.settings)

        self.status = QLabel("")
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setObjectName("notice")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.progress = QProgressBar()
        self.progress.hide()
        layout.addWidget(self.progress)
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
        self.start_button = QPushButton(tr("Diski aktar"))
        self.start_button.setObjectName("convert")
        self.start_button.clicked.connect(self.start)
        actions.addWidget(self.start_button)
        layout.addLayout(actions)
        self.refresh_output_location()
        self.update_type()

    def update_type(self):
        kind = self.kind.currentData()
        self.format.clear()
        for extension in AUDIO_FORMATS if kind == "cd" else VIDEO_FORMATS:
            self.format.addItem(extension.upper(), extension)
        self.format.setCurrentIndex(self.format.findData("wav" if kind == "cd" else "mp4"))
        selection_range = (-1, 99999) if kind == "bluray" else (0, 99)
        self.selection.setRange(*selection_range)
        self.selection.setValue(self.selection.minimum())
        self.selection.setSpecialValueText(tr("Tüm parçalar") if kind == "cd" else tr("Otomatik"))
        self.selection_label.setText(tr({"cd": N_("Parça"), "dvd": N_("DVD başlığı"), "bluray": N_("Oynatma listesi")}[kind]))
        self.source.setPlaceholderText(tr("Sürücü veya CUE dosyası") if kind == "cd" else tr("Sürücü, disk klasörü veya ISO imajı"))

    def populate_sources(self):
        self.source_menu.clear()
        for drive in optical_drives():
            self.source_menu.addAction(drive, lambda *, path=drive: self.source.setText(path))
        if self.kind.currentData() != "cd":
            self.source_menu.addAction(tr("Disk klasörü"), self.choose_source_directory)
        self.source_menu.addAction(tr("Disk imajı"), self.choose_image)

    def choose_image(self):
        filters = tr("CD imajı (*.cue)") if self.kind.currentData() == "cd" else tr("Disk imajı (*.iso *.img)")
        path, _ = QFileDialog.getOpenFileName(self, tr("Disk imajı"), "", filters)
        if path:
            self.source.setText(path)

    def choose_source_directory(self):
        path = QFileDialog.getExistingDirectory(self, tr("Disk klasörü"))
        if path:
            self.source.setText(path)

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
        source = self.source.text().strip()
        if not source:
            self.status.setText(tr("Bir disk sürücüsü veya imajı seçin."))
            return
        options = DiscOptions(
            Path(source), self.kind.currentData(), self.format.currentData(), self.output_directory, self.selection.value(),
        )
        self.output = []
        self.open_button.hide()
        self.settings.setEnabled(False)
        self.start_button.hide()
        self.cancel_button.setEnabled(True)
        self.cancel_button.show()
        self.progress.setRange(0, 0)
        self.progress.show()
        self.status.setText(tr("Disk okunuyor…"))
        self.worker = DiscThread(options)
        self.worker.progress.connect(self.update_progress)
        self.worker.saved.connect(self.saved)
        self.worker.failed.connect(self.status.setText)
        self.worker.finished.connect(self._finished)
        self.worker.start()

    def update_progress(self, value):
        if not self.worker.isInterruptionRequested():
            self.progress.setRange(0, 0 if value < 0 else 100)
            self.progress.setValue(int(value * 100))

    def saved(self, output):
        self.output = output
        text = trn("{count} parça kaydedildi.", len(output)) if len(output) > 1 else tr("Kaydedildi: {name}", name=output[0].name)
        self.status.setText(text)

    def _finished(self):
        self.worker.deleteLater()
        self.worker = None
        self.cancel_button.hide()
        self.progress.hide()
        self.settings.setEnabled(True)
        self.start_button.show()
        self.open_button.setVisible(bool(self.output))
        if self.close_when_done:
            super().reject()

    def cancel(self):
        if self.worker:
            self.cancel_button.setEnabled(False)
            self.status.setText(tr("Aktarım durduruluyor…"))
            self.worker.requestInterruption()

    def open_output(self):
        if self.output:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.output[0].parent)))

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
