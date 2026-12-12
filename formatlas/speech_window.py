"""Desktop controls for turning plain text into WAV files."""

from pathlib import Path

from PySide6.QtCore import QSettings, QStandardPaths, QThread, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDoubleSpinBox, QFileDialog, QFormLayout, QHBoxLayout, QListWidget,
    QPlainTextEdit, QProgressBar, QSpinBox, QTabWidget, QVBoxLayout, QWidget,
)

from .app import button, label
from .i18n import tr, trn
from .output_preferences import default_output_directory
from .ui import workspace_title
from .speech_tools import SpeechCancelled, SpeechError, SpeechOptions, installed_voices, read_speech_text, synthesize_speech


class VoiceThread(QThread):
    loaded = Signal(list)
    failed = Signal(str)

    def run(self):
        try:
            voices = installed_voices(self.isInterruptionRequested)
        except SpeechCancelled:
            return
        except SpeechError as error:
            self.failed.emit(str(error))
        else:
            self.loaded.emit(voices)


class SpeechThread(QThread):
    done = Signal(int, object)
    failed = Signal(int, str)
    progress = Signal(int)

    def __init__(self, files, text, directory, downloads, options):
        super().__init__()
        self.files = files
        self.text = text
        self.directory = directory
        self.downloads = downloads
        self.options = options

    def run(self):
        jobs = self.files or [None]
        for row, source in enumerate(jobs):
            if self.isInterruptionRequested():
                return
            index = row if source is not None else -1
            try:
                text = read_speech_text(source) if source else self.text
                default = source.parent / "Formatlas" if source else self.downloads
                result = synthesize_speech(
                    text, self.directory or default, source.stem if source else tr("Seslendirme"), self.options,
                    cancelled=self.isInterruptionRequested,
                    progress=lambda part: self.progress.emit(round(100 * (row + part) / len(jobs))),
                )
            except SpeechCancelled:
                return
            except (SpeechError, OSError) as error:
                self.failed.emit(index, str(error))
            else:
                self.done.emit(index, result)
            self.progress.emit(round(100 * (row + 1) / len(jobs)))


class SpeechWindow(QDialog):
    def __init__(self, parent, *, output_settings: QSettings | None = None):
        super().__init__(parent)
        self.setWindowTitle(tr("Formatlas · Metni seslendir"))
        self.setObjectName("root")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setAcceptDrops(True)
        self.resize(780, 490)
        self.setMinimumSize(660, 430)
        self.paths: list[Path] = []
        self.outputs: list[Path] = []
        self.output_dir: Path | None = None
        self.output_settings = output_settings
        self.downloads = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DownloadLocation) or Path.home() / "Downloads") / "Formatlas"
        self.worker: SpeechThread | None = None
        self.voice_worker: VoiceThread | None = None
        self.close_after_work = False
        self.errors = 0

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)
        root.addWidget(workspace_title(tr("Metni seslendir")))
        body = QHBoxLayout()
        root.addLayout(body, 1)
        self.tabs = QTabWidget()
        self.text = QPlainTextEdit()
        self.text.setAccessibleName(tr("Seslendirilecek metin"))
        self.text.setPlaceholderText(tr("Seslendirilecek metni yazın veya yapıştırın…"))
        self.tabs.addTab(self.text, tr("Metin"))
        file_tab = QWidget()
        file_layout = QVBoxLayout(file_tab)
        bar = QHBoxLayout()
        bar.addWidget(button(tr("TXT ekle"), self.choose_files, "add"))
        self.remove_button = button(tr("Çıkar"), self.remove_file)
        bar.addWidget(self.remove_button)
        bar.addStretch()
        file_layout.addLayout(bar)
        self.files = QListWidget()
        self.files.setAccessibleName(tr("Seslendirilecek metin dosyaları"))
        file_layout.addWidget(self.files)
        self.tabs.addTab(file_tab, tr("Metin dosyaları"))
        body.addWidget(self.tabs, 1)

        self.settings = QWidget()
        self.settings.setFixedWidth(290)
        form = QFormLayout(self.settings)
        self.voice = QComboBox()
        form.addRow(tr("Windows sesi"), self.voice)
        self.rate = QDoubleSpinBox()
        self.rate.setRange(0.5, 2)
        self.rate.setValue(1)
        self.rate.setSingleStep(0.1)
        self.rate.setSuffix("×")
        form.addRow(tr("Okuma hızı"), self.rate)
        self.volume = QSpinBox()
        self.volume.setRange(0, 100)
        self.volume.setValue(100)
        self.volume.setSuffix(" %")
        form.addRow(tr("Ses seviyesi"), self.volume)
        self.location = label("", "small", True)
        form.addRow(tr("Kayıt klasörü"), self.location)
        location = QHBoxLayout()
        location.addWidget(button(tr("Seç"), self.choose_output))
        location.addWidget(button(tr("Sıfırla"), self.reset_output, "textButton"))
        location.addStretch()
        form.addRow("", location)
        body.addWidget(self.settings)

        self.progress_bar = QProgressBar()
        self.progress_bar.setFixedHeight(5)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.hide()
        root.addWidget(self.progress_bar)
        self.status = label(tr("Windows sesleri yükleniyor…"), "notice", True)
        root.addWidget(self.status)
        actions = QHBoxLayout()
        self.result_button = button(tr("Çıktı klasörünü aç"), self.open_output)
        self.result_button.hide()
        actions.addWidget(self.result_button)
        actions.addStretch()
        self.stop_button = button(tr("Durdur"), self.stop)
        self.stop_button.hide()
        actions.addWidget(self.stop_button)
        self.start_button = button(tr("WAV oluştur"), self.start, "convert")
        actions.addWidget(self.start_button)
        root.addLayout(actions)
        self.tabs.currentChanged.connect(self.refresh)
        self.text.textChanged.connect(self.refresh)
        self.files.currentRowChanged.connect(self.refresh)
        self.voice_worker = VoiceThread()
        self.voice_worker.loaded.connect(self.voices_loaded)
        self.voice_worker.failed.connect(self.status.setText)
        self.voice_worker.finished.connect(self.voices_finished)
        self.refresh()
        self.voice_worker.start()

    def voices_loaded(self, voices):
        for voice in voices:
            self.voice.addItem(f"{voice.name} · {voice.language}", voice)
        self.status.setText("" if voices else tr("Kurulu bir Windows sesi bulunamadı."))

    def voices_finished(self):
        self.voice_worker.deleteLater()
        self.voice_worker = None
        self.refresh()
        if self.close_after_work:
            super().reject()

    def refresh(self):
        ready = self.worker is None and self.voice_worker is None and self.voice.count() > 0
        text_mode = self.tabs.currentIndex() == 0
        self.start_button.setEnabled(ready and bool(self.text.toPlainText().strip() if text_mode else self.paths))
        self.remove_button.setEnabled(self.worker is None and self.files.currentRow() >= 0)
        self.refresh_output_location()

    @property
    def output_directory(self) -> Path | None:
        return self.output_dir or default_output_directory(self.output_settings)

    def refresh_output_location(self):
        destination = self.output_directory
        if destination is not None:
            path = str(destination)
            self.location.setToolTip(path)
            self.location.setText(self.location.fontMetrics().elidedText(path, Qt.TextElideMode.ElideMiddle, 175))
        else:
            self.location.setToolTip("")
            self.location.setText(tr("İndirilenler / Formatlas") if self.tabs.currentIndex() == 0 else tr("Kaynak klasörü / Formatlas"))

    def choose_files(self):
        paths, _ = QFileDialog.getOpenFileNames(self, tr("Metin dosyalarını seçin"), "", tr("Metin dosyaları (*.txt)"))
        self.add_paths([Path(path) for path in paths])

    def add_paths(self, paths):
        if self.worker:
            return
        for path in paths:
            path = path.resolve()
            if path.is_file() and path.suffix.lower() == ".txt" and path not in self.paths:
                self.paths.append(path)
                self.files.addItem(path.name)
                self.files.item(self.files.count() - 1).setToolTip(str(path))
        if self.paths:
            self.tabs.setCurrentIndex(1)
            if self.files.currentRow() < 0:
                self.files.setCurrentRow(0)
        self.refresh()

    def remove_file(self):
        row = self.files.currentRow()
        if self.worker is None and row >= 0:
            self.paths.pop(row)
            self.files.takeItem(row)
            self.refresh()

    def choose_output(self):
        directory = QFileDialog.getExistingDirectory(self, tr("Çıktı klasörü"), str(self.output_directory or ""))
        if directory:
            self.output_dir = Path(directory)
            self.refresh_output_location()

    def reset_output(self):
        self.output_dir = None
        self.refresh_output_location()

    def start(self):
        if not self.start_button.isEnabled():
            return
        try:
            options = SpeechOptions(self.voice.currentData(), self.rate.value(), self.volume.value())
        except SpeechError as error:
            self.status.setText(str(error))
            return
        self.outputs = []
        self.errors = 0
        files = self.paths.copy() if self.tabs.currentIndex() == 1 else []
        for row, path in enumerate(files):
            self.files.item(row).setText(path.name)
            self.files.item(row).setToolTip(str(path))
        self.worker = SpeechThread(
            files, self.text.toPlainText() if not files else "", self.output_directory, self.downloads, options,
        )
        self.worker.done.connect(self.completed)
        self.worker.failed.connect(self.failed)
        self.worker.progress.connect(self.progress_bar.setValue)
        self.worker.finished.connect(self.finished_work)
        self.tabs.setEnabled(False)
        self.settings.setEnabled(False)
        self.result_button.hide()
        self.stop_button.setEnabled(True)
        self.stop_button.show()
        self.progress_bar.setValue(0)
        self.progress_bar.show()
        self.status.setText(tr("Seslendirme oluşturuluyor…"))
        self.refresh()
        self.worker.start()

    def completed(self, row, path):
        self.outputs.append(path)
        if row >= 0:
            self.files.item(row).setText(tr("{name} · Tamamlandı", name=self.paths[row].name))
            self.files.item(row).setToolTip(str(path))

    def failed(self, row, message):
        self.errors += 1
        if row >= 0:
            self.files.item(row).setText(tr("{name} · Hata", name=self.paths[row].name))
            self.files.item(row).setToolTip(message)
        self.status.setText(message)

    def finished_work(self):
        cancelled = self.worker.isInterruptionRequested()
        self.worker.deleteLater()
        self.worker = None
        self.tabs.setEnabled(True)
        self.settings.setEnabled(True)
        self.stop_button.hide()
        self.progress_bar.hide()
        self.result_button.setVisible(bool(self.outputs))
        if cancelled:
            self.status.setText(trn("Durduruldu. {count} WAV dosyası oluşturuldu.", len(self.outputs)))
        elif self.outputs:
            created = trn("{count} WAV dosyası oluşturuldu.", len(self.outputs))
            if self.errors:
                errors = trn("{count} hata.", self.errors)
                self.status.setText(tr("{created} {errors}", created=created, errors=errors))
            else:
                self.status.setText(created)
        self.refresh()
        if self.close_after_work:
            super().reject()

    def stop(self):
        if self.worker:
            self.worker.requestInterruption()
            self.stop_button.setEnabled(False)
            self.status.setText(tr("Durduruluyor…"))

    def open_output(self):
        if self.outputs:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.outputs[-1].parent)))

    def dragEnterEvent(self, event):
        if not self.worker and any(url.isLocalFile() for url in event.mimeData().urls()):
            event.acceptProposedAction()

    def dropEvent(self, event):
        if not self.worker:
            self.add_paths([Path(url.toLocalFile()) for url in event.mimeData().urls() if url.isLocalFile()])
            event.acceptProposedAction()

    def reject(self):
        if self.worker or self.voice_worker:
            self.close_after_work = True
            if self.voice_worker:
                self.voice_worker.requestInterruption()
            self.stop()
        else:
            super().reject()

    def closeEvent(self, event):
        if self.worker or self.voice_worker:
            self.reject()
            event.ignore()
        else:
            super().closeEvent(event)
