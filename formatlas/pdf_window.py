"""Desktop controls for PDF merge, split and export."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QSettings, QThread, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout, QFrame, QHBoxLayout, QLabel, QLineEdit,
    QListWidget, QProgressBar, QPushButton, QScrollArea, QSpinBox, QVBoxLayout, QWidget,
)

from .ebook_tools import EBOOK_FORMATS, EbookError, EbookOptions, ebook_engine
from .i18n import tr, trn
from .output_preferences import default_output_directory
from .pdf_tools import GROUPED_PDF_OPERATIONS, PDF_OPERATIONS, PdfCancelled, PdfError, PdfOptions, document_extensions, process_pdf
from .ui import workspace_title


class PdfThread(QThread):
    done = Signal(list, list)
    failed = Signal(list, str)
    progress = Signal(int)

    def __init__(self, sources: list[Path], options: PdfOptions, use_source_folder: bool):
        super().__init__()
        self.sources = sources
        self.options = options
        self.use_source_folder = use_source_folder

    def run(self):
        groups = ([list(range(len(self.sources)))] if self.options.operation in GROUPED_PDF_OPERATIONS
                  else [[i] for i in range(len(self.sources))])
        try:
            for index, rows in enumerate(groups):
                if self.isInterruptionRequested():
                    return
                paths = [self.sources[row] for row in rows]
                options = self.options
                if self.use_source_folder:
                    options = replace(options, output_dir=paths[0].parent / "Formatlas")
                try:
                    outputs = process_pdf(
                        paths, options, cancelled=self.isInterruptionRequested,
                        progress=lambda value: self.progress.emit(round(100 * (index + value) / len(groups))),
                    )
                except PdfCancelled:
                    return
                except (PdfError, OSError) as error:
                    self.failed.emit(rows, str(error))
                else:
                    self.done.emit(rows, outputs)
                self.progress.emit(round(100 * (index + 1) / len(groups)))
        finally:
            self.options = None


def _button(label, slot, role=""):
    control = QPushButton(label)
    control.setObjectName(role)
    control.clicked.connect(slot)
    return control


class PdfWindow(QDialog):
    def __init__(self, parent, *, output_settings: QSettings | None = None):
        super().__init__(parent)
        self.setWindowTitle(tr("Formatlas · PDF ve belgeler"))
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setAcceptDrops(True)
        self.resize(850, 540)
        self.setMinimumSize(750, 480)
        self.paths: list[Path] = []
        self.output_dir: Path | None = None
        self.outputs: list[Path] = []
        self.worker: PdfThread | None = None
        self.errors = 0
        self.close_after_work = False
        self.preferences = QSettings("Formatlas", "Formatlas")
        self.output_settings = output_settings if output_settings is not None else self.preferences
        engine_path = self.preferences.value("ebook/engineDirectory", "", type=str)
        self.ebook_engine_dir = Path(engine_path) if engine_path else None

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 20, 20, 20)
        root.setSpacing(12)
        root.addWidget(workspace_title(tr("PDF ve belgeler")))
        body = QHBoxLayout()
        body.setSpacing(12)
        root.addLayout(body, 1)
        queue_card = QFrame()
        queue_card.setObjectName("card")
        left = QVBoxLayout(queue_card)
        left.setContentsMargins(16, 16, 16, 16)
        left.setSpacing(12)
        queue_title = QLabel(tr("Dosyalar"))
        queue_title.setObjectName("section")
        left.addWidget(queue_title)
        body.addWidget(queue_card, 1)
        toolbar = QHBoxLayout()
        self.add_button = _button(tr("PDF ekle"), self.choose_files, "add")
        toolbar.addWidget(self.add_button)
        self.up = _button(tr("Yukarı"), lambda: self.move_row(-1))
        self.down = _button(tr("Aşağı"), lambda: self.move_row(1))
        self.remove_button = _button(tr("Çıkar"), self.remove)
        for control in (self.up, self.down, self.remove_button):
            toolbar.addWidget(control)
        toolbar.addStretch()
        left.addLayout(toolbar)
        self.files = QListWidget()
        self.files.setAccessibleName(tr("PDF listesi"))
        self.files.currentRowChanged.connect(self.refresh)
        left.addWidget(self.files, 1)

        settings_card = QFrame()
        settings_card.setObjectName("card")
        settings_card.setFixedWidth(332)
        settings_layout = QVBoxLayout(settings_card)
        settings_layout.setContentsMargins(16, 16, 16, 16)
        settings_layout.setSpacing(12)
        settings_title = QLabel(tr("İşlem ayarları"))
        settings_title.setObjectName("section")
        settings_layout.addWidget(settings_title)
        scroll = QScrollArea()
        scroll.setObjectName("settingsScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        settings_layout.addWidget(scroll, 1)
        self.settings = QWidget()
        self.settings.setObjectName("settingsBody")
        scroll.setWidget(self.settings)
        form = QFormLayout(self.settings)
        form.setContentsMargins(0, 0, 0, 0)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.operation = QComboBox()
        self.operation.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.operation.setMinimumContentsLength(12)
        self.operation.currentTextChanged.connect(self.operation.setToolTip)
        for key, caption in PDF_OPERATIONS.items():
            self.operation.addItem(tr(caption), key)
        form.addRow(tr("İşlem"), self.operation)
        self.compress_merge = QCheckBox(tr("Birleşen PDF’yi kayıpsız sıkıştır"))
        self.compress_merge.setChecked(True)
        form.addRow(self.compress_merge)
        self.pages = QLineEdit()
        self.pages.setObjectName("outputField")
        self.pages.setPlaceholderText(tr("Tümü (ör. 1-3, 5)"))
        form.addRow(tr("Sayfalar"), self.pages)
        self.dpi = QSpinBox()
        self.dpi.setRange(36, 600)
        self.dpi.setValue(150)
        self.dpi.setSuffix(" DPI")
        form.addRow(tr("Çözünürlük"), self.dpi)
        self.password = QLineEdit()
        self.password.setObjectName("outputField")
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        self.password.setPlaceholderText(tr("İsteğe bağlı"))
        form.addRow(tr("PDF parolası"), self.password)
        self.new_password = QLineEdit()
        self.new_password.setObjectName("outputField")
        self.new_password.setEchoMode(QLineEdit.EchoMode.Password)
        form.addRow(tr("Yeni parola"), self.new_password)
        self.ebook_format = QComboBox()
        for key, caption in EBOOK_FORMATS.items():
            self.ebook_format.addItem(tr(caption), key)
        form.addRow(tr("Çıktı biçimi"), self.ebook_format)
        ebook_buttons = QHBoxLayout()
        ebook_buttons.addWidget(_button(tr("Klasör seç"), self.choose_ebook_engine))
        ebook_buttons.addWidget(_button(tr("Otomatik"), self.reset_ebook_engine, "textButton"))
        ebook_buttons.addStretch()
        form.addRow("Calibre", ebook_buttons)
        self.ebook_engine_row = form.rowCount() - 1
        self.location = QLabel(tr("Kaynak klasörü / Formatlas"))
        self.location.setObjectName("small")
        self.location.setTextFormat(Qt.TextFormat.PlainText)
        self.location.setWordWrap(True)
        form.addRow(tr("Kayıt klasörü"), self.location)
        location_buttons = QHBoxLayout()
        location_buttons.addWidget(_button(tr("Seç"), self.choose_output))
        location_buttons.addWidget(_button(tr("Sıfırla"), self.reset_output, "textButton"))
        location_buttons.addStretch()
        form.addRow("", location_buttons)
        self.hint = QLabel()
        self.hint.setObjectName("small")
        self.hint.setWordWrap(True)
        form.addRow(self.hint)
        body.addWidget(settings_card)

        self.progress_bar = QProgressBar()
        self.progress_bar.setFixedHeight(5)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.hide()
        left.addWidget(self.progress_bar)
        self.status = QLabel(tr("Dosyaları ekleyin veya bu pencereye sürükleyin."))
        self.status.setObjectName("notice")
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        left.addWidget(self.status)
        self.open_button = _button(tr("Çıktı klasörünü aç"), self.open_output)
        self.open_button.hide()
        left.addWidget(self.open_button, alignment=Qt.AlignmentFlag.AlignLeft)
        self.cancel_button = _button(tr("Durdur"), self.cancel)
        self.cancel_button.hide()
        self.start_button = _button(tr("Başlat"), self.start, "convert")
        settings_layout.addWidget(self.start_button)
        settings_layout.addWidget(self.cancel_button)
        self.operation.currentIndexChanged.connect(self.update_operation)
        self.update_operation()
        self.refresh_output_location()
        self.refresh()

    def update_operation(self):
        operation = self.operation.currentData()
        form = self.settings.layout()
        form.setRowVisible(self.compress_merge, operation == "merge")
        from_images = operation == "from-images"
        ebook = operation == "ebook"
        from_document = operation in ("markdown", "word-pdf", "caj-pdf", "ebook")
        form.setRowVisible(self.dpi, from_images or operation in ("png", "jpg"))
        form.setRowVisible(
            self.pages, not from_document and operation not in GROUPED_PDF_OPERATIONS
            and operation not in ("compress", "encrypt", "decrypt"),
        )
        form.setRowVisible(self.password, not from_images and operation not in ("caj-pdf", "ebook"))
        form.labelForField(self.password).setText(tr("Belge parolası") if operation == "word-pdf" else tr("PDF parolası"))
        form.setRowVisible(self.new_password, operation == "encrypt")
        form.setRowVisible(self.ebook_format, ebook)
        form.setRowVisible(self.ebook_engine_row, ebook)
        if from_images:
            self.add_button.setText(tr("Görsel ekle"))
            self.files.setAccessibleName(tr("Görsel listesi"))
        elif ebook:
            self.add_button.setText(tr("E-kitap ekle"))
            self.files.setAccessibleName(tr("E-kitap listesi"))
        elif from_document:
            self.add_button.setText(tr("Belge ekle"))
            self.files.setAccessibleName(tr("Belge listesi"))
        else:
            self.add_button.setText(tr("PDF ekle"))
            self.files.setAccessibleName(tr("PDF listesi"))
        hints = {
            "merge": tr("Belgeler listedeki sırayla birleştirilir."),
            "from-images": tr("Her görsel listedeki sırayla bir sayfa olur."),
            "compress": tr("Kayıpsız sıkıştırma uygulanır."),
            "markdown": tr("Başlık, liste, tablo ve seçilebilir metin Markdown dosyasına aktarılır."),
            "word-pdf": tr("DOCX ve DOC için Microsoft Word veya LibreOffice gerekir."),
            "caj-pdf": tr("Desteklenen CAJ türleri çevrimdışı dönüştürülür. Taranmış sayfalar görsel olarak aktarılır."),
            "doc": tr("Düzenlenebilir metin aktarılır. Microsoft Word veya LibreOffice gerekir."),
            "docx": tr("Seçilebilir metin düzenlenebilir olarak aktarılır."),
            "xlsx": tr("Bulunan tablolar ayrı sayfalara aktarılır."),
            "xls": tr("Bulunan tablolar eski Excel biçimine aktarılır."),
        }
        self.hint.setToolTip("")
        if ebook:
            try:
                engine = ebook_engine(self.ebook_engine_dir)
            except EbookError as error:
                hints["ebook"] = str(error)
            else:
                hints["ebook"] = tr("Calibre hazır. Korumasız e-kitaplar dönüştürülebilir.")
                self.hint.setToolTip(str(engine))
        self.hint.setText(hints.get(operation, ""))
        self.refresh()

    def refresh(self):
        idle = self.worker is None
        row = self.files.currentRow()
        required = 2 if self.operation.currentData() == "merge" else 1
        self.add_button.setEnabled(idle)
        self.up.setEnabled(idle and row > 0)
        self.down.setEnabled(idle and 0 <= row < len(self.paths) - 1)
        self.remove_button.setEnabled(idle and row >= 0)
        self.start_button.setEnabled(idle and len(self.paths) >= required)

    def choose_files(self):
        formats = document_extensions(self.operation.currentData())
        patterns = " ".join(f"*{extension}" for extension in sorted(formats))
        paths, _ = QFileDialog.getOpenFileNames(
            self, tr("Dosyaları seçin"), "", tr("Desteklenen dosyalar ({patterns})", patterns=patterns),
        )
        self.add_paths([Path(path) for path in paths])

    def choose_ebook_engine(self):
        directory = QFileDialog.getExistingDirectory(self, tr("Calibre klasörünü seçin"), str(self.ebook_engine_dir or ""))
        if directory:
            try:
                engine = ebook_engine(Path(directory))
            except EbookError as error:
                self.status.setText(str(error))
                return
            self.ebook_engine_dir = engine.parent
            self.preferences.setValue("ebook/engineDirectory", str(engine.parent))
            self.update_operation()

    def reset_ebook_engine(self):
        self.ebook_engine_dir = None
        self.preferences.remove("ebook/engineDirectory")
        self.update_operation()

    def add_paths(self, paths: list[Path]):
        if self.worker:
            return
        extensions = document_extensions(self.operation.currentData())
        for path in paths:
            path = path.resolve()
            if path.is_file() and path.suffix.lower() in extensions and path not in self.paths:
                self.paths.append(path)
                self.files.addItem(path.name)
        if self.paths and self.files.currentRow() < 0:
            self.files.setCurrentRow(0)
        self.refresh()

    def move_row(self, direction: int):
        row = self.files.currentRow()
        target = row + direction
        if not self.worker and row >= 0 and 0 <= target < len(self.paths):
            item = self.files.takeItem(row)
            self.paths.insert(target, self.paths.pop(row))
            self.files.insertItem(target, item)
            self.files.setCurrentRow(target)
            self.refresh()

    def remove(self):
        row = self.files.currentRow()
        if not self.worker and row >= 0:
            self.paths.pop(row)
            self.files.takeItem(row)
            self.refresh()

    @property
    def output_directory(self) -> Path | None:
        return self.output_dir or default_output_directory(self.output_settings)

    def refresh_output_location(self):
        self.location.setText(str(self.output_directory or tr("Kaynak klasörü / Formatlas")))

    def choose_output(self):
        directory = QFileDialog.getExistingDirectory(self, tr("Çıktı klasörünü seçin"), str(self.output_directory or ""))
        if directory:
            self.output_dir = Path(directory)
            self.refresh_output_location()

    def reset_output(self):
        self.output_dir = None
        self.refresh_output_location()

    def start(self):
        if self.worker or not self.start_button.isEnabled():
            return
        operation = self.operation.currentData()
        extensions = document_extensions(operation)
        if any(path.suffix.lower() not in extensions for path in self.paths):
            self.status.setText(tr("Listede bu işleme uygun olmayan dosyalar var. Dosyaları listeden çıkarın."))
            return
        destination = self.output_directory
        try:
            ebook = EbookOptions(self.ebook_format.currentData(), self.ebook_engine_dir)
            if operation == "ebook":
                ebook_engine(ebook.engine_dir)
            options = PdfOptions(
                operation, destination or self.paths[0].parent / "Formatlas",
                password=self.password.text() or None, pages=self.pages.text(), dpi=self.dpi.value(),
                new_password=self.new_password.text() if operation == "encrypt" else None,
                ebook=ebook,
                compress_after_merge=self.compress_merge.isChecked(),
            )
        except (PdfError, EbookError) as error:
            self.status.setText(str(error))
            return
        self.password.clear()
        self.new_password.clear()
        self.outputs = []
        self.errors = 0
        for row, path in enumerate(self.paths):
            self.files.item(row).setText(path.name)
            self.files.item(row).setToolTip(str(path))
        self.worker = PdfThread(self.paths.copy(), options, destination is None)
        self.worker.done.connect(self._succeeded)
        self.worker.failed.connect(self._failed)
        self.worker.progress.connect(self.progress_bar.setValue)
        self.worker.finished.connect(self._finished)
        self.settings.setEnabled(False)
        self.cancel_button.setEnabled(True)
        self.cancel_button.show()
        self.open_button.hide()
        self.progress_bar.setValue(0)
        self.progress_bar.show()
        self.status.setText(tr("Dosyalar işleniyor…"))
        self.refresh()
        self.worker.start()

    def _succeeded(self, rows, paths):
        self.outputs.extend(paths)
        for row in rows:
            self.files.item(row).setText(tr("{name} · Tamamlandı", name=self.paths[row].name))
            self.files.item(row).setToolTip("\n".join(map(str, paths)))

    def _failed(self, rows, message):
        for row in rows:
            self.files.item(row).setText(tr("{name} · Hata", name=self.paths[row].name))
            self.files.item(row).setToolTip(message)
        self.errors += 1
        self.status.setText(message)

    def _finished(self):
        stopped = self.worker.isInterruptionRequested()
        self.worker.deleteLater()
        self.worker = None
        self.settings.setEnabled(True)
        self.progress_bar.hide()
        self.cancel_button.hide()
        self.open_button.setVisible(bool(self.outputs))
        if stopped:
            self.status.setText(trn("Durduruldu. {count} çıktı oluşturuldu.", len(self.outputs)))
        elif self.outputs:
            self.status.setText(
                tr(
                    "{summary} {errors}",
                    summary=trn("{count} çıktı oluşturuldu.", len(self.outputs)),
                    errors=trn("{count} hata.", self.errors),
                )
            )
        self.refresh()
        if self.close_after_work:
            super().reject()

    def open_output(self):
        if self.outputs:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.outputs[-1].parent)))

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
