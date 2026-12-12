"""Shared queue ordering, cancellation, and optional parallel execution."""

import os
import re
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event, Lock
from typing import TypeVar

from PySide6.QtCore import QSettings, QThread
from PySide6.QtWidgets import QDialog, QFileDialog, QMenu, QPushButton, QSpinBox

from .i18n import tr
from .queue_plan import QUEUE_FILTER, QUEUE_SUFFIX


_T = TypeVar("_T")
_NUMBERS = re.compile(r"([0-9]+)")


def natural_name(path: Path) -> tuple[str | int, ...]:
    return tuple(int(part) if index % 2 else part for index, part in enumerate(_NUMBERS.split(path.name.casefold())))


def queue_order(path: Path, mode: str):
    name = natural_name(path)
    if mode == "name":
        return name
    try:
        info = path.stat()
    except OSError:
        return 1, 0, name
    value = info.st_size if mode == "size" else -info.st_mtime_ns
    return 0, value, name


def queue_sort_button(action: Callable[[str], None]) -> QPushButton:
    button = QPushButton(tr("Sırala"))
    menu = QMenu(button)
    menu.addAction(tr("Ada göre"), lambda: action("name"))
    menu.addAction(tr("Küçük boyuttan büyüğe"), lambda: action("size"))
    menu.addAction(tr("En yeni önce"), lambda: action("newest"))
    button.setMenu(menu)
    return button


def choose_queue_file(parent, *, save: bool) -> Path | None:
    dialog = QFileDialog(parent, tr("Kuyruğu kaydet") if save else tr("Kuyruğu aç"), "", tr(QUEUE_FILTER))
    if save:
        dialog.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
        dialog.setDefaultSuffix(QUEUE_SUFFIX[1:])
    else:
        dialog.setFileMode(QFileDialog.FileMode.ExistingFile)
    selected = Path(dialog.selectedFiles()[0]) if dialog.exec() == QDialog.DialogCode.Accepted else None
    dialog.deleteLater()
    return selected


def parallel_jobs_control(settings: QSettings, key: str) -> QSpinBox:
    jobs = QSpinBox()
    jobs.setRange(1, os.cpu_count() or 1)
    jobs.setAccessibleName(tr("Eşzamanlı iş sayısı"))
    jobs.setValue(settings.value(key, 1, type=int))
    jobs.valueChanged.connect(lambda value: settings.setValue(key, value))
    return jobs


class QueueThread(QThread):
    def __init__(self, workers: int = 1):
        super().__init__()
        self.workers = max(1, workers)
        self._stop = Event()

    def requestInterruption(self):
        self._stop.set()
        super().requestInterruption()

    def cancelled(self) -> bool:
        return self._stop.is_set()

    def run_queue(self, items: Sequence[_T], process: Callable[[_T], None]) -> None:
        workers = min(self.workers, len(items))
        if workers <= 1:
            for item in items:
                if self.cancelled():
                    break
                process(item)
            return

        remaining = iter(items)
        lock = Lock()
        exhausted = object()

        def consume():
            while not self.cancelled():
                with lock:
                    item = next(remaining, exhausted)
                if item is exhausted or self.cancelled():
                    return
                process(item)

        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="Formatlas") as executor:
            futures = [executor.submit(consume) for _ in range(workers)]
            for future in futures:
                future.result()
