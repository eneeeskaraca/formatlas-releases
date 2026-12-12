"""Optional desktop actions after a conversion queue finishes."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from PySide6.QtCore import QThread, QTimer, Qt
from PySide6.QtWidgets import (
    QApplication, QComboBox, QDialog, QLabel, QMessageBox, QPushButton, QSystemTrayIcon, QVBoxLayout, QWidget,
)

from .i18n import N_, tr, trn


def _report(parent: QWidget, message: str):
    box = QMessageBox(QMessageBox.Icon.Information, "Formatlas", message, QMessageBox.StandardButton.Ok, parent)
    box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    box.setWindowModality(Qt.WindowModality.NonModal)
    box.show()


def _working() -> bool:
    for widget in QApplication.allWidgets():
        for attribute in ("worker", "voice_worker"):
            worker = getattr(widget, attribute, None)
            if isinstance(worker, QThread) and worker.isRunning():
                return True
    return False


def _shutdown():
    program = Path(os.environ["SystemRoot"]) / "System32" / "shutdown.exe"
    # Windows implies /f when /t is positive. The dialog owns the countdown.
    subprocess.run([str(program), "/s", "/t", "0"], check=True, capture_output=True,
                   creationflags=subprocess.CREATE_NO_WINDOW, timeout=5)


_OTHER_WORK = N_("Başka bir Formatlas işlemi sürdüğü için bilgisayar açık kalacak.")


class ShutdownCountdown(QDialog):
    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setWindowTitle(tr("Bilgisayar kapatılacak"))
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.seconds_left = 30
        layout = QVBoxLayout(self)
        self.countdown = QLabel()
        self._update_countdown()
        layout.addWidget(self.countdown)
        cancel = QPushButton(tr("Kapatmayı iptal et"))
        cancel.clicked.connect(self.reject)
        layout.addWidget(cancel)
        cancel.setFocus()
        self.timer = QTimer(self, interval=1000, timerType=Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self._tick)
        self.timer.start()

    def _update_countdown(self):
        self.countdown.setText(trn("Kuyruk tamamlandı. Bilgisayar {count} saniye sonra kapatılacak.", self.seconds_left))

    def _tick(self):
        owner = self.parentWidget()
        if _working():
            self.reject()
            _report(owner, tr(_OTHER_WORK))
            return
        self.seconds_left -= 1
        if self.seconds_left > 0:
            self._update_countdown()
            return
        self.accept()
        try:
            _shutdown()
        except (OSError, subprocess.SubprocessError, KeyError):
            _report(owner, tr("Windows bilgisayarı kapatma isteğini tamamlayamadı."))

    def done(self, result: int):
        self.timer.stop()
        super().done(result)


class QueueCompletion(QComboBox):
    def __init__(self, window: QWidget):
        super().__init__()
        self.owner = window
        self.action = None
        self.tray = None
        self.tray_timeout = QTimer(self, interval=12000, singleShot=True)
        self.addItem(tr("Hiçbiri"))
        self.addItem(tr("Bildirim göster"), "notify")
        if os.name == "nt":
            self.addItem(tr("Bilgisayarı kapat"), "shutdown")
        self.setAccessibleName(tr("İşlem bitince"))
        self.setToolTip(tr("Kapatma yalnızca tüm işler başarılı olduğunda, 30 saniye sonra gerçekleşir."))

    def begin(self):
        self.action = self.currentData()

    def complete(self, summary: str, *, cancelled: bool, all_succeeded: bool):
        action, self.action = self.action, None
        if action == "shutdown":
            self.setCurrentIndex(0)
        if cancelled:
            return
        if action == "notify":
            self._notify(summary)
        elif action == "shutdown" and all_succeeded:
            if _working():
                _report(self.owner, tr(_OTHER_WORK))
            elif not any(isinstance(widget, ShutdownCountdown) and widget.isVisible()
                         for widget in QApplication.topLevelWidgets()):
                ShutdownCountdown(self.owner).show()

    def _notify(self, summary: str):
        if not (QSystemTrayIcon.isSystemTrayAvailable() and QSystemTrayIcon.supportsMessages()):
            _report(self.owner, summary)
            return
        shared = getattr(self.owner.window(), "tray_icon", None)
        if shared is not None and shared.isVisible():
            shared.showMessage(tr("Formatlas · İşlem bitti"), summary, QSystemTrayIcon.MessageIcon.Information)
            return
        if self.tray is None:
            icon = self.owner.windowIcon()
            if icon.isNull() and self.owner.parentWidget() is not None:
                icon = self.owner.parentWidget().windowIcon()
            self.tray = QSystemTrayIcon(icon, self)
            self.tray_timeout.timeout.connect(self.tray.hide)
        self.tray.show()
        self.tray.showMessage(tr("Formatlas · İşlem bitti"), summary, QSystemTrayIcon.MessageIcon.Information)
        self.tray_timeout.start()
