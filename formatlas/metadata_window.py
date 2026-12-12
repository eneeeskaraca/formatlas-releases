"""Batch metadata cleanup workspace."""

from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QSettings, QSignalBlocker, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QHeaderView, QProgressBar, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget,
)

from .app import button, label
from .converter import collect_files
from .i18n import retranslate_text, tr, trn
from .metadata_tools import (
    ALL_METADATA, APPEARANCE_METADATA, DEFAULT_METADATA, METADATA_EXTENSIONS, METADATA_OPTIONS,
    MetadataError, MetadataResult, clean_metadata,
)
from .output_preferences import default_output_directory
from .queue_tools import QueueThread


@dataclass
class MetadataEntry:
    source: Path
    result: MetadataResult | None = None
    selection: frozenset[str] | None = None
    status: str = "ready"


class MetadataWorker(QueueThread):
    completed = Signal(int, object)
    failed = Signal(int, str)

    def __init__(self, jobs, destination, selection):
        super().__init__()
        self.jobs = jobs
        self.destination = destination
        self.selection = selection

    def run(self):
        self.run_queue(self.jobs, self._clean_one)

    def _clean_one(self, job):
        index, path = job
        try:
            result = clean_metadata(path, self.destination, remove=self.selection)
        except MetadataError as error:
            self.failed.emit(index, str(error))
        else:
            self.completed.emit(index, result)


class MetadataWindow(QWidget):
    def __init__(self, parent, *, output_settings: QSettings | None = None):
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.entries: list[MetadataEntry] = []
        self.destination = None
        self.output_settings = output_settings
        self.worker = None
        self.latest_output = None
        self.finished_count = 0

        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        layout.addWidget(self._build_options())
        card = QFrame()
        card.setObjectName("card")
        files = QVBoxLayout(card)
        files.setContentsMargins(16, 16, 16, 16)
        files.setSpacing(10)

        files.addWidget(label(tr("JPG ve PNG dosyalarını ekleyin veya buraya bırakın."), "small", True))
        controls = QHBoxLayout()
        self.add_button = button(tr("Dosya ekle"), self.choose_files, "add")
        self.add_folder_button = button(tr("Klasör ekle"), self.choose_folder)
        self.remove_button = button(tr("Listeden çıkar"), self.remove_selected, "textButton")
        controls.addWidget(self.add_button)
        controls.addWidget(self.add_folder_button)
        controls.addStretch()
        controls.addWidget(self.remove_button)
        files.addLayout(controls)

        self.table = QTableWidget(0, 3)
        self.table.setAccessibleName(tr("Temizlenecek görseller"))
        self.table.setHorizontalHeaderLabels((tr("Dosya"), tr("Durum"), tr("Temizlenen bilgiler")))
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(36)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.table.itemSelectionChanged.connect(self._update_controls)
        self.table.cellDoubleClicked.connect(self._open_row)
        files.addWidget(self.table, 1)
        layout.addWidget(card, 1)

        output_row = QHBoxLayout()
        self.location = label(tr("Kayıt yeri · {location}", location=tr("Kaynak klasörü / Formatlas")), "small", True)
        self.folder_button = button(tr("Klasör seç…"), self.choose_output)
        output_row.addWidget(self.location, 1)
        output_row.addWidget(self.folder_button)
        layout.addLayout(output_row)
        self.progress = QProgressBar()
        self.progress.setAccessibleName(tr("Metadata temizleme ilerlemesi"))
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(5)
        self.progress.hide()
        layout.addWidget(self.progress)

        actions = QHBoxLayout()
        self.status = label("", "notice", True)
        self.open_button = button(tr("Çıktı klasörünü aç"), self.open_output)
        self.cancel_button = button(tr("Durdur"), self.cancel)
        self.start_button = button(tr("Temiz kopya oluştur"), self.start, "convert")
        actions.addWidget(self.status, 1)
        actions.addWidget(self.open_button)
        actions.addWidget(self.cancel_button)
        actions.addWidget(self.start_button)
        layout.addLayout(actions)
        self.refresh_output_location()

    def _build_options(self):
        card = QFrame()
        card.setObjectName("card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(16, 10, 16, 12)
        layout.setSpacing(6)
        heading = QHBoxLayout()
        heading.addWidget(label(tr("Silinecek bilgiler"), "fieldLabel"), 1)
        self.select_all_button = button(tr("Tümünü seç"), lambda: self._set_selection(ALL_METADATA), "textButton")
        self.clear_selection_button = button(tr("Seçimi temizle"), lambda: self._set_selection(frozenset()), "textButton")
        heading.addWidget(self.select_all_button)
        heading.addWidget(self.clear_selection_button)
        layout.addLayout(heading)
        options = QGridLayout()
        options.setHorizontalSpacing(24)
        self.options = {}
        for index, (key, title) in enumerate(METADATA_OPTIONS.items()):
            checkbox = QCheckBox(tr(title))
            checkbox.setChecked(key in DEFAULT_METADATA)
            checkbox.toggled.connect(self._selection_changed)
            self.options[key] = checkbox
            options.addWidget(checkbox, index // 3, index % 3)
        self.options["orientation"].setToolTip(tr("Yön bilgisi XMP’de de kayıtlıysa XMP’yi seçin."))
        layout.addLayout(options)
        self.appearance_hint = label(
            tr("ICC profili veya yön bilgisi silinirse görüntünün ekrandaki görünümü değişebilir."), "small", True,
        )
        self.appearance_hint.hide()
        layout.addWidget(self.appearance_hint)
        return card

    @property
    def busy(self) -> bool:
        return self.worker is not None

    def _update_controls(self):
        selection = self._selected_metadata()
        destination = self.output_directory
        for control in (self.add_button, self.add_folder_button, self.folder_button):
            control.setEnabled(not self.busy)
        for control in self.options.values():
            control.setEnabled(not self.busy)
        self.select_all_button.setEnabled(not self.busy and selection != ALL_METADATA)
        self.clear_selection_button.setEnabled(not self.busy and bool(selection))
        self.appearance_hint.setVisible(bool(selection & APPEARANCE_METADATA))
        self.remove_button.setEnabled(not self.busy and self.table.selectionModel().hasSelection())
        self.start_button.setEnabled(
            not self.busy and bool(selection) and any(self._needs_copy(entry, selection, destination) for entry in self.entries)
        )
        self.cancel_button.setVisible(self.busy)
        self.open_button.setVisible(not self.busy and self.latest_output is not None)

    def _selected_metadata(self) -> frozenset[str]:
        return frozenset(key for key, control in self.options.items() if control.isChecked())

    def _needs_copy(self, entry: MetadataEntry, selection: frozenset[str], destination: Path | None) -> bool:
        destination = destination or entry.source.parent / "Formatlas"
        return entry.result is None or entry.selection != selection or entry.result.destination.parent != destination

    def _set_selection(self, selection):
        for key, checkbox in self.options.items():
            with QSignalBlocker(checkbox):
                checkbox.setChecked(key in selection)
        self._selection_changed()

    def _selection_changed(self):
        if self.busy:
            return
        self.status.setText("" if self._selected_metadata() else tr("Silinecek en az bir bilgi türü seçin."))
        self._update_controls()

    def choose_files(self):
        if not self.busy:
            paths, _ = QFileDialog.getOpenFileNames(self, tr("Görselleri seçin"), "", tr("Görseller (*.jpg *.jpeg *.png)"))
            if paths:
                self.add_paths([Path(path) for path in paths])

    def choose_folder(self):
        directory = QFileDialog.getExistingDirectory(self, tr("Görsel klasörünü seçin"))
        if directory:
            self.add_paths([Path(directory)])

    def add_paths(self, paths):
        if self.busy:
            return
        try:
            candidates, ignored = collect_files(paths)
        except OSError as error:
            self.status.setText(tr("Dosyalar okunamadı. {error}", error=error))
            return
        known = {entry.source for entry in self.entries}
        for source in candidates:
            if source.suffix.casefold() not in METADATA_EXTENSIONS:
                ignored += 1
            elif source not in known:
                index = self.table.rowCount()
                self.entries.append(MetadataEntry(source))
                self.table.insertRow(index)
                for column, text in enumerate((source.name, tr("Hazır"), "—")):
                    self.table.setItem(index, column, QTableWidgetItem(text))
                self.table.item(index, 0).setToolTip(str(source))
        if ignored:
            self.status.setText(trn("{count} öğe atlandı. JPG, JPEG veya PNG dosyası seçin.", ignored))
        else:
            self.status.clear()
        self._update_controls()

    def remove_selected(self):
        if self.busy:
            return
        for index in sorted((row.row() for row in self.table.selectionModel().selectedRows()), reverse=True):
            del self.entries[index]
            self.table.removeRow(index)
        self._update_controls()

    @property
    def output_directory(self) -> Path | None:
        return self.destination or default_output_directory(self.output_settings)

    def refresh_output_location(self):
        location = str(self.output_directory) if self.output_directory else tr("Kaynak klasörü / Formatlas")
        self.location.setText(tr("Kayıt yeri · {location}", location=location))
        self._update_controls()

    def choose_output(self):
        directory = QFileDialog.getExistingDirectory(self, tr("Temiz kopyaların klasörünü seçin"), str(self.output_directory or ""))
        if directory:
            self.destination = Path(directory)
            self.refresh_output_location()

    def start(self):
        if self.busy:
            return
        selection = self._selected_metadata()
        destination = self.output_directory
        jobs = [(index, entry.source) for index, entry in enumerate(self.entries) if self._needs_copy(entry, selection, destination)]
        if not selection or not jobs:
            return
        self.finished_count = 0
        self.error_count = 0
        for index, _ in jobs:
            self.entries[index].status = "waiting"
            self._row_status(index, tr("Bekliyor"), "—")
        self.progress.setRange(0, len(jobs))
        self.progress.setValue(0)
        self.progress.show()
        self.cancel_button.setEnabled(True)
        self.worker = MetadataWorker(jobs, destination, selection)
        self.worker.completed.connect(self._completed)
        self.worker.failed.connect(self._failed)
        self.worker.finished.connect(self._finished)
        self.status.setText(tr("Temiz kopyalar hazırlanıyor…"))
        self._update_controls()
        self.worker.start()

    def _row_status(self, index, state, details):
        self.table.item(index, 1).setText(state)
        item = self.table.item(index, 2)
        item.setText(details)
        item.setToolTip(details)

    def _removed_summary(self, result: MetadataResult) -> str:
        return ", ".join(retranslate_text(item) for item in result.removed) or tr("Seçilen bilgi bulunmadı")

    def retranslate_ui(self):
        for index, entry in enumerate(self.entries):
            if entry.status == "saved" and entry.result is not None:
                self._row_status(index, tr("Kaydedildi"), self._removed_summary(entry.result))

    def _completed(self, index, result):
        self.entries[index].result = result
        self.entries[index].selection = self.worker.selection
        self.entries[index].status = "saved"
        self.latest_output = result.destination
        self._row_status(index, tr("Kaydedildi"), self._removed_summary(result))
        self.finished_count += 1
        self.progress.setValue(self.finished_count + self.error_count)

    def _failed(self, index, error):
        self.entries[index].status = "error"
        self._row_status(index, tr("Hata"), error)
        self.error_count += 1
        self.progress.setValue(self.finished_count + self.error_count)

    def _finished(self):
        stopped = self.worker.cancelled() and self.finished_count + self.error_count < len(self.worker.jobs)
        for index, _ in self.worker.jobs:
            if self.entries[index].status == "waiting":
                self.entries[index].status = "ready"
                self._row_status(index, tr("Hazır"), "—")
        self.worker.deleteLater()
        self.worker = None
        summary = trn("{count} temiz kopya kaydedildi.", self.finished_count)
        if self.error_count:
            summary = tr("{summary} {errors}", summary=summary, errors=trn("{count} dosya işlenemedi.", self.error_count))
        if stopped:
            summary = tr("İşlem durduruldu. {summary}", summary=summary)
        self.status.setText(summary)
        self.progress.hide()
        self._update_controls()

    def cancel(self):
        if self.worker is not None:
            self.worker.requestInterruption()
            self.cancel_button.setEnabled(False)
            self.status.setText(tr("Geçerli dosya tamamlanınca durdurulacak."))

    def open_output(self):
        if self.latest_output is not None:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.latest_output.parent)))

    def _open_row(self, row, column):
        result = self.entries[row].result
        if result is not None:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(result.destination.parent)))

    def closeEvent(self, event):
        if self.busy:
            self.cancel()
            event.ignore()
        else:
            super().closeEvent(event)

    def dragEnterEvent(self, event):
        if not self.busy and any(url.isLocalFile() for url in event.mimeData().urls()):
            event.acceptProposedAction()

    def dropEvent(self, event):
        if not self.busy:
            self.add_paths([Path(url.toLocalFile()) for url in event.mimeData().urls() if url.isLocalFile()])
            event.acceptProposedAction()
