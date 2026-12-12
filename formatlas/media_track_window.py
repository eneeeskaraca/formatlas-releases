"""Inspect a local source and select its numbered media streams."""

from PySide6.QtCore import QThread, Qt, Signal
from PySide6.QtWidgets import QDialog, QHBoxLayout, QListWidget, QListWidgetItem, QVBoxLayout

from .app import button, label
from .i18n import tr
from .media import MediaError, probe


class TrackProbe(QThread):
    loaded = Signal(object)
    failed = Signal(str)

    def __init__(self, source):
        super().__init__()
        self.source = source

    def run(self):
        try:
            info = probe(self.source)
        except (MediaError, OSError) as error:
            self.failed.emit(str(error))
        else:
            self.loaded.emit(info.tracks)


class MediaTrackWindow(QDialog):
    def __init__(self, parent, source, *, extraction, pick_audio, kinds, selected):
        super().__init__(parent)
        self.setWindowTitle(tr("Formatlas · Kaynak kanalları"))
        self.setObjectName("root")
        self.resize(590, 395)
        self.extraction = extraction
        self.pick_audio = pick_audio
        self.kinds = kinds
        self.selected = selected
        self.result_indices: tuple[int, ...] = ()
        self.audio_number: int | None = None
        self.close_when_ready = False
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.addWidget(label(source.name, "section", wrap=True))
        self.items = QListWidget()
        self.items.setAccessibleName(tr("Kaynak medya kanalları"))
        root.addWidget(self.items, 1)
        self.status = label(tr("Kanallar okunuyor…"), "notice", wrap=True)
        root.addWidget(self.status)
        bar = QHBoxLayout()
        bar.addStretch()
        bar.addWidget(button(tr("Kapat"), self.reject))
        self.apply = button(tr("Seçimi uygula") if extraction else tr("Bu sesi kullan"), self.accept, "convert")
        self.apply.setEnabled(False)
        self.apply.setVisible(extraction or pick_audio)
        bar.addWidget(self.apply)
        root.addLayout(bar)
        self.items.currentRowChanged.connect(self.refresh)
        self.items.itemChanged.connect(self.refresh)
        self.worker = TrackProbe(source)
        self.worker.loaded.connect(self.loaded)
        self.worker.failed.connect(self.status.setText)
        self.worker.finished.connect(self.probe_finished)
        self.worker.start()

    def loaded(self, tracks):
        if self.close_when_ready:
            return
        for track in tracks:
            item = QListWidgetItem(track.description)
            item.setData(Qt.ItemDataRole.UserRole, track)
            item.setToolTip(track.description)
            if self.extraction:
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                checked = track.index in self.selected if self.selected else track.kind in self.kinds
                item.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
            self.items.addItem(item)
        self.status.setText("" if tracks else tr("Kaynakta okunabilir medya kanalı bulunamadı."))
        if self.items.count():
            self.items.setCurrentRow(0)

    def probe_finished(self):
        self.worker.deleteLater()
        self.worker = None
        self.refresh()
        if self.close_when_ready:
            super().reject()

    def checked_indices(self):
        return tuple(self.items.item(row).data(Qt.ItemDataRole.UserRole).index for row in range(self.items.count())
                     if self.items.item(row).checkState() == Qt.CheckState.Checked)

    def refresh(self):
        current = self.items.currentItem()
        track = current.data(Qt.ItemDataRole.UserRole) if current else None
        available = bool(self.checked_indices()) if self.extraction else bool(self.pick_audio and track and track.kind == "audio")
        self.apply.setEnabled(self.worker is None and available)

    def accept(self):
        if not self.apply.isEnabled():
            return
        if self.extraction:
            self.result_indices = self.checked_indices()
        else:
            self.audio_number = self.items.currentItem().data(Qt.ItemDataRole.UserRole).ordinal
        super().accept()

    def reject(self):
        if self.worker:
            self.close_when_ready = True
            self.status.setText(tr("Kanalların okunması tamamlanıyor…"))
        else:
            super().reject()

    def closeEvent(self, event):
        if self.worker:
            self.reject()
            event.ignore()
        else:
            super().closeEvent(event)
