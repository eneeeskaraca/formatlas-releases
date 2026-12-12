"""Optional silence after each audio source in a join."""

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QDoubleSpinBox, QHBoxLayout, QHeaderView, QLabel, QPushButton,
    QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from .i18n import tr


class AudioGapWindow(QDialog):
    def __init__(self, parent, sources: list[Path], initial: dict[Path, float]):
        super().__init__(parent)
        self.setWindowTitle(tr("Parçalar arası sessizlik"))
        self.resize(560, 420)
        self.fields: dict[Path, QDoubleSpinBox] = {}
        layout = QVBoxLayout(self)
        table = QTableWidget(len(sources), 2)
        table.setHorizontalHeaderLabels((tr("Parça"), tr("Sonrasındaki sessizlik")))
        table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        table.verticalHeader().hide()
        for index, path in enumerate(sources):
            name = QTableWidgetItem(path.name)
            name.setToolTip(str(path))
            name.setFlags(name.flags() & ~Qt.ItemFlag.ItemIsEditable)
            table.setItem(index, 0, name)
            seconds = self.seconds(initial.get(path, 0))
            seconds.setAccessibleName(tr("{name} dosyasından sonraki sessizlik", name=path.name))
            table.setCellWidget(index, 1, seconds)
            self.fields[path] = seconds
        layout.addWidget(table)

        defaults = QHBoxLayout()
        defaults.addWidget(QLabel(tr("Tüm aralıklar")))
        default = self.seconds(0)
        default.setAccessibleName(tr("Tüm aralıkların süresi"))
        defaults.addWidget(default)
        apply_all = QPushButton(tr("Tümüne uygula"))
        apply_all.clicked.connect(lambda: self.set_all(default.value()))
        defaults.addWidget(apply_all)
        defaults.addStretch()
        layout.addLayout(defaults)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText(tr("Kaydet"))
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(tr("Vazgeç"))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    @staticmethod
    def seconds(value: float) -> QDoubleSpinBox:
        field = QDoubleSpinBox()
        field.setRange(0, 3600)
        field.setDecimals(3)
        field.setSuffix(tr(" sn"))
        field.setSpecialValueText(tr("Yok"))
        field.setValue(value)
        return field

    def set_all(self, value: float):
        for field in self.fields.values():
            field.setValue(value)

    def gaps(self) -> dict[Path, float]:
        return {path: field.value() for path, field in self.fields.items()}
