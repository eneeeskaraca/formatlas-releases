"""Desktop controls for opening and creating archives."""

from pathlib import Path

from PySide6.QtCore import QSettings, Qt, QThread, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QComboBox, QDialog, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget, QPushButton, QVBoxLayout

from .i18n import tr, trn
from .output_preferences import default_output_directory
from .ui import workspace_title

from .archive_tools import (
    ARCHIVE_EXTENSIONS, ArchiveCreationCancelled, ArchiveCreationError, ExtractionCancelled, ExtractionError,
    create_archive, extract_archive,
)


class ArchiveThread(QThread):
    success = Signal(int, object)
    created = Signal(object)
    failure = Signal(int, str)

    def __init__(self, paths, destination, passphrase, output_format=None, name=""):
        super().__init__()
        self.paths = paths
        self.destination = destination
        self.passphrase = passphrase
        self.output_format = output_format
        self.name = name

    def run(self):
        try:
            if self.output_format:
                try:
                    output = create_archive(
                        self.paths, self.destination, self.output_format, self.name, cancelled=self.isInterruptionRequested,
                    )
                except ArchiveCreationCancelled:
                    return
                except (ArchiveCreationError, OSError) as error:
                    self.failure.emit(-1, str(error))
                else:
                    self.created.emit(output)
                return
            for index, path in enumerate(self.paths):
                if self.isInterruptionRequested():
                    return
                try:
                    result = extract_archive(path, self.destination, self.passphrase, cancelled=self.isInterruptionRequested)
                except ExtractionCancelled:
                    return
                except (ExtractionError, OSError) as error:
                    self.failure.emit(index, str(error))
                else:
                    self.success.emit(index, result)
        finally:
            self.passphrase = None


class ArchiveWindow(QDialog):
    def __init__(self, parent, *, output_settings: QSettings | None = None):
        super().__init__(parent)
        self.setWindowTitle(tr("Formatlas · Arşiv"))
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setAcceptDrops(True)
        self.resize(640, 460)
        self.paths = []
        self.destination = None
        self.output_settings = output_settings
        self.latest_output = None
        self.worker = None
        self.close_after_work = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(12)
        layout.addWidget(workspace_title(tr("Arşiv")))
        self.mode = QComboBox()
        self.mode.setAccessibleName(tr("Arşiv işlemi"))
        self.mode.addItem(tr("ZIP, RAR veya 7z aç"), None)
        self.mode.addItem(tr("ZIP oluştur"), "zip")
        self.mode.addItem(tr("7z oluştur"), "7z")
        layout.addWidget(self.mode)
        self.controls = QHBoxLayout()
        self.add_button = self.button(tr("Arşiv ekle"), self.choose_files, "add")
        self.add_folder = self.button(tr("Klasör ekle"), self.choose_folder)
        self.remove_button = self.button(tr("Listeden çıkar"), self.remove)
        self.controls.addStretch()
        self.folder_button = self.button(tr("Kayıt klasörünü seç"), self.choose_output)
        layout.addLayout(self.controls)
        self.list = QListWidget()
        self.list.setAccessibleName(tr("Arşiv listesi"))
        self.list.currentRowChanged.connect(self.refresh)
        layout.addWidget(self.list, 1)
        self.location = QLabel(tr("Kaynak klasörü / Formatlas"))
        self.location.setObjectName("small")
        self.location.setTextFormat(Qt.TextFormat.PlainText)
        self.location.setWordWrap(True)
        layout.addWidget(self.location)
        self.password = QLineEdit()
        self.password.setObjectName("outputField")
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        self.password.setPlaceholderText(tr("Arşiv parolası (isteğe bağlı)"))
        self.password.setAccessibleName(tr("Arşiv parolası"))
        layout.addWidget(self.password)
        self.name = QLineEdit()
        self.name.setObjectName("outputField")
        self.name.setPlaceholderText(tr("Arşiv adı (isteğe bağlı)"))
        self.name.setAccessibleName(tr("Arşiv adı"))
        layout.addWidget(self.name)
        self.status = QLabel(tr("Arşivleri ekleyin veya bu pencereye sürükleyin."))
        self.status.setObjectName("notice")
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.controls = QHBoxLayout()
        self.open_button = self.button(tr("Son çıktı klasörünü aç"), self.open_output)
        self.open_button.hide()
        self.controls.addStretch()
        self.cancel_button = self.button(tr("Durdur"), self.cancel)
        self.cancel_button.hide()
        self.start_button = self.button(tr("Arşivleri aç"), self.start, "convert")
        layout.addLayout(self.controls)
        self.mode.currentIndexChanged.connect(self.update_mode)
        self.refresh_output_location()
        self.update_mode()

    def button(self, text, action, role=""):
        button = QPushButton(text)
        button.setObjectName(role)
        button.clicked.connect(action)
        self.controls.addWidget(button)
        return button

    def refresh(self):
        idle = self.worker is None
        self.mode.setEnabled(idle)
        self.add_button.setEnabled(idle)
        self.add_folder.setEnabled(idle)
        self.remove_button.setEnabled(idle and self.list.currentRow() >= 0)
        self.folder_button.setEnabled(idle)
        self.password.setEnabled(idle)
        self.name.setEnabled(idle)
        self.start_button.setEnabled(idle and bool(self.paths))

    def update_mode(self):
        creating = bool(self.mode.currentData())
        self.add_button.setText(tr("Dosya ekle") if creating else tr("Arşiv ekle"))
        self.add_folder.setVisible(creating)
        self.password.setVisible(not creating)
        self.name.setVisible(creating)
        self.start_button.setText(tr("Arşiv oluştur") if creating else tr("Arşivleri aç"))
        self.status.setText(tr("Dosya ve klasörleri ekleyin.") if creating else tr("Arşivleri ekleyin veya bu pencereye sürükleyin."))
        self.refresh()

    def choose_files(self):
        creating = bool(self.mode.currentData())
        title = tr("Dosyaları seçin") if creating else tr("Arşiv seçin")
        filters = tr("Tüm dosyalar (*)") if creating else tr("Arşivler (*.zip *.rar *.7z)")
        files, _ = QFileDialog.getOpenFileNames(self, title, "", filters)
        self.add_paths([Path(file) for file in files])

    def choose_folder(self):
        directory = QFileDialog.getExistingDirectory(self, tr("Arşive eklenecek klasörü seçin"))
        if directory:
            self.add_paths([Path(directory)])

    def add_paths(self, paths):
        if self.worker:
            return
        creating = bool(self.mode.currentData())
        for path in paths:
            path = path.absolute() if creating else path.resolve()
            valid = (path.is_file() or path.is_dir()) if creating else (path.is_file() and path.suffix.lower() in ARCHIVE_EXTENSIONS)
            if valid and path not in self.paths:
                self.paths.append(path)
                self.list.addItem(path.name)
                self.list.item(self.list.count() - 1).setToolTip(str(path))
        if self.paths and self.list.currentRow() < 0:
            self.list.setCurrentRow(0)
        self.refresh()

    def remove(self):
        row = self.list.currentRow()
        if self.worker is None and row >= 0:
            self.paths.pop(row)
            self.list.takeItem(row)
            self.refresh()

    @property
    def output_directory(self) -> Path | None:
        return self.destination or default_output_directory(self.output_settings)

    def refresh_output_location(self):
        self.location.setText(str(self.output_directory or tr("Kaynak klasörü / Formatlas")))

    def choose_output(self):
        directory = QFileDialog.getExistingDirectory(self, tr("Çıktı klasörünü seçin"), str(self.output_directory or ""))
        if directory:
            self.destination = Path(directory)
            self.refresh_output_location()

    def start(self):
        if self.worker or not self.paths:
            return
        output_format = self.mode.currentData()
        if not output_format and any(path.suffix.lower() not in ARCHIVE_EXTENSIONS or not path.is_file() for path in self.paths):
            self.status.setText(tr("Arşiv açmak için listedeki diğer dosya ve klasörleri çıkarın."))
            return
        self.latest_output = None
        self.success_count = self.error_count = 0
        self.open_button.hide()
        for index, path in enumerate(self.paths):
            self.list.item(index).setText(path.name)
            self.list.item(index).setToolTip(str(path))
        self.worker = ArchiveThread(
            self.paths.copy(), self.output_directory, self.password.text() or None,
            output_format=output_format, name=self.name.text(),
        )
        self.password.clear()
        self.worker.success.connect(self.succeeded)
        self.worker.created.connect(self.created)
        self.worker.failure.connect(self.failed)
        self.worker.finished.connect(self._finished)
        self.status.setText(tr("Arşiv oluşturuluyor…") if output_format else tr("Arşivler açılıyor…"))
        self.cancel_button.setEnabled(True)
        self.cancel_button.show()
        self.refresh()
        self.worker.start()

    def succeeded(self, index, result):
        self.success_count += 1
        self.latest_output = result.destination
        self.list.item(index).setText(trn("{name} · {count} dosya", result.file_count, name=self.paths[index].name))
        self.list.item(index).setToolTip(str(result.destination))

    def failed(self, index, error):
        self.error_count += 1
        if index >= 0:
            self.list.item(index).setText(tr("{name} · Hata", name=self.paths[index].name))
            self.list.item(index).setToolTip(error)
        self.status.setText(error)

    def created(self, path):
        self.latest_output = path
        self.status.setText(tr("Kaydedildi: {name}", name=path.name))

    def _finished(self):
        stopped = self.worker.isInterruptionRequested()
        creating = bool(self.worker.output_format)
        self.worker.deleteLater()
        self.worker = None
        self.cancel_button.hide()
        self.open_button.setVisible(self.latest_output is not None)
        if stopped and creating and self.latest_output is None:
            self.status.setText(tr("Arşiv oluşturma durduruldu."))
        elif stopped and not creating:
            self.status.setText(trn("Durduruldu. {count} arşiv açıldı.", self.success_count))
        elif self.success_count:
            self.status.setText(
                tr(
                    "{summary} {errors}",
                    summary=trn("{count} arşiv açıldı.", self.success_count),
                    errors=trn("{count} hata.", self.error_count),
                )
            )
        self.refresh()
        if self.close_after_work:
            super().reject()

    def open_output(self):
        if self.latest_output:
            folder = self.latest_output.parent if self.latest_output.is_file() else self.latest_output
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def cancel(self):
        if self.worker:
            self.worker.requestInterruption()
            self.cancel_button.setEnabled(False)
            self.status.setText(tr("Durduruluyor…"))

    def reject(self):
        if self.worker:
            self.close_after_work = True
            self.cancel()
        else:
            super().reject()

    def closeEvent(self, event):
        if self.worker:
            self.close_after_work = True
            self.cancel()
            event.ignore()
        else:
            super().closeEvent(event)

    def dragEnterEvent(self, event):
        if self.worker is None and event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        if self.worker is None:
            self.add_paths([Path(url.toLocalFile()) for url in event.mimeData().urls() if url.isLocalFile()])
            event.acceptProposedAction()
