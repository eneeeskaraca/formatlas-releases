"""Batch rename with a live preview and undo for the most recent change."""

from pathlib import Path

from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout, QFrame,
    QHBoxLayout, QHeaderView, QLineEdit, QSpinBox, QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from .app import button, label
from .i18n import tc, tr, trn
from .ui import workspace_title
from .rename_tools import RenameChange, RenameError, RenameOptions, apply_rename, plan_rename, rename_issues


class RenameThread(QThread):
    completed = Signal(list)
    failed = Signal(str)

    def __init__(self, plan: list[RenameChange]):
        super().__init__()
        self.plan = plan

    def run(self):
        try:
            reverse = apply_rename(self.plan)
        except (OSError, RenameError) as error:
            self.failed.emit(str(error))
        else:
            self.completed.emit(reverse)


class RenameWindow(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle(tr("Formatlas · Toplu yeniden adlandır"))
        self.setObjectName("root")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setAcceptDrops(True)
        self.resize(1000, 540)
        self.setMinimumSize(750, 510)
        self.paths: list[Path] = []
        self.plan: list[RenameChange] = []
        self.undo_plan: list[RenameChange] = []
        self.worker: RenameThread | None = None
        self.undoing = False
        self.message = ""

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(12)
        root.addWidget(workspace_title(tr("Toplu yeniden adlandır")))
        body = QHBoxLayout()
        root.addLayout(body, 1)
        left = QVBoxLayout()
        body.addLayout(left, 1)
        bar = QHBoxLayout()
        left.addLayout(bar)
        self.add_button = button(tr("Dosya ekle"), self.choose_files, "add")
        self.folder_button = button(tr("Klasör ekle"), self.choose_folder)
        self.remove_button = button(tr("Listeden çıkar"), self.remove)
        for control in (self.add_button, self.folder_button, self.remove_button):
            bar.addWidget(control)
        bar.addStretch()
        self.up = button("↑", lambda: self.move(-1))
        self.down = button("↓", lambda: self.move(1))
        self.up.setAccessibleName(tr("Seçili dosyayı yukarı taşı"))
        self.down.setAccessibleName(tr("Seçili dosyayı aşağı taşı"))
        bar.addWidget(self.up)
        bar.addWidget(self.down)

        self.table = QTableWidget(0, 2)
        self.table.setAccessibleName(tr("Dosya adlarının önizlemesi"))
        self.table.setHorizontalHeaderLabels((tr("Mevcut ad"), tr("Yeni ad")))
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.itemSelectionChanged.connect(self.update_selection)
        left.addWidget(self.table, 1)

        self.rules = QFrame()
        self.rules.setObjectName("card")
        form = QFormLayout(self.rules)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        body.addWidget(self.rules)
        self.preview_timer = QTimer(self)
        self.preview_timer.setSingleShot(True)
        self.preview_timer.setInterval(120)
        self.preview_timer.timeout.connect(self.refresh_preview)

        self.base = self._field(form, tr("Temel ad"), tr("Mevcut adı kullan"))
        self.find = self._field(form, tr("Bul"))
        self.replacement = self._field(form, tr("Değiştir"), tr("Boş bırakılırsa silinir"))
        self.prefix = self._field(form, tr("Ön ek"))
        self.suffix = self._field(form, tr("Son ek"))
        self.case = QComboBox()
        self.case.addItems((tr("Koru"), tr("Küçük harf"), tr("Büyük harf")))
        self.case.currentIndexChanged.connect(self.schedule_preview)
        form.addRow(tr("Harf biçimi"), self.case)
        self.extension_mode = QComboBox()
        self.extension_mode.addItems((tr("Koru"), tr("Değiştir"), tr("Kaldır")))
        self.extension_mode.currentIndexChanged.connect(self.schedule_preview)
        form.addRow(tr("Uzantı"), self.extension_mode)
        self.extension = self._field(form, tr("Yeni uzantı"), tr("Ör. jpeg"))
        self.extension.setToolTip(tr("Dosya uzantısı değişir. Dosya içeriği aynı kalır."))
        self.number = QCheckBox(tr("Adın sonuna sıra numarası ekle"))
        self.number.toggled.connect(self.schedule_preview)
        form.addRow(self.number)
        self.first_number = QSpinBox()
        self.first_number.setRange(0, 999999999)
        self.first_number.setValue(1)
        self.first_number.valueChanged.connect(self.schedule_preview)
        self.first_number_label = label(tc("rename", "Başlangıç"))
        form.addRow(self.first_number_label, self.first_number)
        self.digits = QSpinBox()
        self.digits.setRange(1, 9)
        self.digits.setValue(3)
        self.digits.valueChanged.connect(self.schedule_preview)
        form.addRow(tr("En az hane"), self.digits)

        self.status = label("", "notice", wrap=True)
        self.status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        root.addWidget(self.status)
        actions = QHBoxLayout()
        actions.addStretch()
        self.undo_button = button(tr("Son işlemi geri al"), self.undo)
        self.start_button = button(tr("Yeniden adlandır"), self.start, "convert")
        actions.addWidget(self.undo_button)
        actions.addWidget(self.start_button)
        root.addLayout(actions)
        self.refresh_preview()

    def _field(self, form, caption, placeholder=""):
        field = QLineEdit()
        field.setObjectName("outputField")
        field.setMaxLength(255)
        field.setPlaceholderText(placeholder)
        field.textChanged.connect(self.schedule_preview)
        form.addRow(caption, field)
        return field

    def schedule_preview(self):
        if not self.worker:
            self.message = ""
        self.start_button.setEnabled(False)
        self.preview_timer.start()

    def refresh_preview(self):
        form = self.rules.layout()
        form.setRowVisible(self.extension, self.extension_mode.currentIndex() == 1)
        form.setRowVisible(self.first_number, self.number.isChecked())
        form.setRowVisible(self.digits, self.number.isChecked())
        self.replacement.setEnabled(bool(self.find.text()))
        extension_mode = self.extension_mode.currentIndex()
        extension = self.extension.text() if extension_mode == 1 else "" if extension_mode == 2 else None
        options = RenameOptions(
            base=self.base.text(), find=self.find.text(), replace=self.replacement.text(),
            prefix=self.prefix.text(), suffix=self.suffix.text(), case=("keep", "lower", "upper")[self.case.currentIndex()],
            start=self.first_number.value() if self.number.isChecked() else None, digits=self.digits.value(), extension=extension,
        )
        try:
            self.plan = plan_rename(self.paths, options)
            issues = rename_issues(self.plan)
        except OSError as error:
            self.plan = []
            self.status.setText(tr("Dosya adları kontrol edilemedi. {error}", error=error))
            self.start_button.setEnabled(False)
            return
        self.table.setRowCount(len(self.plan))
        for row, (change, issue) in enumerate(zip(self.plan, issues)):
            current = QTableWidgetItem(change.source.name)
            current.setToolTip(str(change.source))
            preview = QTableWidgetItem(change.name or "—")
            if issue:
                font = preview.font()
                font.setBold(True)
                preview.setFont(font)
            preview.setToolTip(f"{change.name}\n{issue}" if issue else change.name)
            self.table.setItem(row, 0, current)
            self.table.setItem(row, 1, preview)
        count = sum(change.changed for change in self.plan)
        missing_extension = extension_mode == 1 and not (extension or "").removeprefix(".")
        issue = next((issue for issue in issues if issue), "")
        notice = self.message
        if not notice:
            if not self.plan:
                notice = tr("Dosyaları ekleyin veya bu pencereye sürükleyin.")
            elif missing_extension:
                notice = tr("Yeni dosya uzantısını girin.")
            else:
                notice = issue or (trn("{count} dosya yeniden adlandırılacak.", count) if count else tr("Bir adlandırma kuralı belirleyin."))
        self.status.setText(notice)
        self.start_button.setEnabled(not self.worker and bool(count) and not issue and not missing_extension)
        self.undo_button.setEnabled(not self.worker and bool(self.undo_plan))
        self.update_selection()

    def update_selection(self):
        rows = self.table.selectionModel().selectedRows()
        single = len(rows) == 1 and not self.worker
        self.remove_button.setEnabled(not self.worker and bool(rows))
        self.up.setEnabled(single and rows[0].row() > 0)
        self.down.setEnabled(single and rows[0].row() + 1 < len(self.paths))

    def choose_files(self):
        names, _ = QFileDialog.getOpenFileNames(self, tr("Yeniden adlandırılacak dosyaları seçin"))
        self.add_paths([Path(name) for name in names])

    def choose_folder(self):
        folder = QFileDialog.getExistingDirectory(self, tr("Dosyaların bulunduğu klasörü seçin"))
        if folder:
            self.add_paths([Path(folder)])

    def add_paths(self, paths: list[Path]):
        if self.worker:
            return
        known = set(self.paths)
        try:
            for path in paths:
                candidates = sorted(path.iterdir(), key=lambda item: item.name.casefold()) if path.is_dir() else (path,)
                for candidate in candidates:
                    candidate = candidate.parent.resolve() / candidate.name
                    if candidate not in known and not candidate.is_symlink() and candidate.is_file():
                        known.add(candidate)
                        self.paths.append(candidate)
        except OSError as error:
            self.message = tr("Bir klasöre erişilemedi. {error}", error=error)
        else:
            self.message = ""
        self.refresh_preview()

    def remove(self):
        for row in sorted((index.row() for index in self.table.selectionModel().selectedRows()), reverse=True):
            del self.paths[row]
        self.message = ""
        self.refresh_preview()

    def move(self, direction):
        row = self.table.currentRow()
        target = row + direction
        if self.worker is None and 0 <= row < len(self.paths) and 0 <= target < len(self.paths):
            self.paths.insert(target, self.paths.pop(row))
            self.message = ""
            self.refresh_preview()
            self.table.selectRow(target)

    def start(self):
        if not self.worker and self.start_button.isEnabled():
            self._run(self.plan, undoing=False)

    def undo(self):
        if not self.worker and self.undo_plan:
            self._run(self.undo_plan, undoing=True)

    def _run(self, plan, *, undoing):
        self.undoing = undoing
        self.preview_timer.stop()
        self.worker = RenameThread(plan.copy())
        self.worker.completed.connect(self._completed)
        self.worker.failed.connect(self._failed)
        self.worker.finished.connect(self._finished)
        self.rules.setEnabled(False)
        for control in (self.start_button, self.undo_button, self.add_button, self.folder_button):
            control.setEnabled(False)
        self.update_selection()
        self.status.setText(tr("Dosya adları değiştiriliyor…"))
        self.worker.start()

    def _completed(self, reverse):
        changed = {change.target: change.source for change in reverse}
        self.paths = [changed.get(path, path) for path in self.paths]
        self.undo_plan = [] if self.undoing else reverse
        for field in (self.base, self.find, self.replacement, self.prefix, self.suffix, self.extension):
            field.clear()
        self.case.setCurrentIndex(0)
        self.extension_mode.setCurrentIndex(0)
        self.number.setChecked(False)
        self.message = (
            trn("{count} dosyanın önceki adı geri alındı.", len(reverse))
            if self.undoing
            else trn("{count} dosya yeniden adlandırıldı.", len(reverse))
        )

    def _failed(self, message):
        self.message = message

    def _finished(self):
        self.worker.deleteLater()
        self.worker = None
        self.preview_timer.stop()
        self.rules.setEnabled(True)
        self.add_button.setEnabled(True)
        self.folder_button.setEnabled(True)
        self.refresh_preview()

    def reject(self):
        if not self.worker:
            super().reject()

    def closeEvent(self, event):
        if self.worker:
            event.ignore()
        else:
            super().closeEvent(event)

    def retranslate_ui(self):
        self.first_number_label.setText(tc("rename", "Başlangıç"))

    def dragEnterEvent(self, event):
        if not self.worker and any(url.isLocalFile() for url in event.mimeData().urls()):
            event.acceptProposedAction()

    def dropEvent(self, event):
        if not self.worker:
            self.add_paths([Path(url.toLocalFile()) for url in event.mimeData().urls() if url.isLocalFile()])
            event.acceptProposedAction()
