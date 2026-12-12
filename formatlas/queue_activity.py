"""Live system activity shown while a conversion queue is running."""

import ctypes
import math
import os
from ctypes import wintypes
from time import monotonic

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QLabel

from .i18n import tr

_PDH_FMT_DOUBLE = 0x200
_PDH_MORE_DATA = 0x800007D2


class _CounterValue(ctypes.Structure):
    _fields_ = [("status", wintypes.DWORD), ("value", ctypes.c_double)]


class _CounterItem(ctypes.Structure):
    _fields_ = [("name", wintypes.LPWSTR), ("counter", _CounterValue)]


class _WindowsActivity:
    def __init__(self):
        self.system_times = ctypes.WinDLL("kernel32.dll").GetSystemTimes
        self.system_times.argtypes = [ctypes.POINTER(wintypes.FILETIME)] * 3
        self.system_times.restype = wintypes.BOOL
        self.previous = self._cpu_times()
        self.query = wintypes.HANDLE()
        self.engine = wintypes.HANDLE()
        try:
            self.pdh = ctypes.WinDLL("pdh.dll")
            size_pointer = ctypes.POINTER(wintypes.DWORD)
            self.pdh.PdhOpenQueryW.argtypes = [wintypes.LPCWSTR, ctypes.c_size_t, ctypes.POINTER(wintypes.HANDLE)]
            self.pdh.PdhAddEnglishCounterW.argtypes = [wintypes.HANDLE, wintypes.LPCWSTR, ctypes.c_size_t, ctypes.POINTER(wintypes.HANDLE)]
            self.pdh.PdhCollectQueryData.argtypes = [wintypes.HANDLE]
            self.pdh.PdhGetFormattedCounterArrayW.argtypes = [wintypes.HANDLE, wintypes.DWORD, size_pointer, size_pointer, ctypes.c_void_p]
            self.pdh.PdhCloseQuery.argtypes = [wintypes.HANDLE]
            if self.pdh.PdhOpenQueryW(None, 0, ctypes.byref(self.query)) == 0:
                code = self.pdh.PdhAddEnglishCounterW(self.query, r"\GPU Engine(*)\Utilization Percentage", 0, ctypes.byref(self.engine))
                if code == 0:
                    self.pdh.PdhCollectQueryData(self.query)
                else:
                    self.close()
        except (OSError, AttributeError):
            self.close()

    def _cpu_times(self):
        idle, kernel, user = (wintypes.FILETIME() for _ in range(3))
        if not self.system_times(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)):
            return None
        return tuple(time.dwLowDateTime + (time.dwHighDateTime << 32) for time in (idle, kernel, user))

    def _cpu(self) -> float | None:
        earlier, self.previous = self.previous, self._cpu_times()
        if earlier is None or self.previous is None:
            return None
        idle, kernel, user = (current - before for current, before in zip(self.previous, earlier))
        total = kernel + user
        return max(0.0, min(100.0, 100 * (total - idle) / total)) if total > 0 else None

    def _gpu(self) -> float | None:
        if not self.engine or self.pdh.PdhCollectQueryData(self.query):
            return None
        for _ in range(2):
            size, count = wintypes.DWORD(), wintypes.DWORD()
            status = self.pdh.PdhGetFormattedCounterArrayW(self.engine, _PDH_FMT_DOUBLE, ctypes.byref(size), ctypes.byref(count), None)
            if status & 0xffffffff != _PDH_MORE_DATA or not size.value:
                return None
            buffer = ctypes.create_string_buffer(size.value)
            status = self.pdh.PdhGetFormattedCounterArrayW(self.engine, _PDH_FMT_DOUBLE, ctypes.byref(size), ctypes.byref(count), buffer)
            if status == 0:
                break
        else:
            return None
        if count.value * ctypes.sizeof(_CounterItem) > ctypes.sizeof(buffer):
            return None
        values = ctypes.cast(buffer, ctypes.POINTER(_CounterItem))
        engines: dict[str, float] = {}
        for index in range(count.value):
            item = values[index]
            if item.counter.status in (0, 1) and item.name and math.isfinite(item.counter.value):
                engine = item.name.split("_luid_", 1)[-1]
                engines[engine] = engines.get(engine, 0) + max(0, item.counter.value)
        return min(100.0, max(engines.values())) if engines else None

    def sample(self) -> tuple[float | None, float | None]:
        return self._cpu(), self._gpu()

    def close(self):
        if self.query:
            self.pdh.PdhCloseQuery(self.query)
            self.query = wintypes.HANDLE()
            self.engine = wintypes.HANDLE()


class QueueActivity(QLabel):
    def __init__(self):
        super().__init__()
        self.setObjectName("small")
        self.setAccessibleName(tr("Geçen süre ve sistem kullanımı"))
        self.started = 0.0
        self.metrics = None
        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self.refresh)
        self.hide()

    def start(self):
        self.started = monotonic()
        if os.name == "nt":
            try:
                self.metrics = _WindowsActivity()
            except (OSError, AttributeError):
                self.metrics = None
        self.setText(tr("Geçen süre {elapsed}", elapsed="00:00"))
        self.show()
        self.timer.start()

    def refresh(self):
        minutes, seconds = divmod(int(monotonic() - self.started), 60)
        values = [tr("Geçen süre {elapsed}", elapsed=f"{minutes:02d}:{seconds:02d}")]
        if self.metrics:
            cpu, gpu = self.metrics.sample()
            if cpu is not None:
                values.append(tr("İşlemci %{percent}", percent=f"{cpu:.0f}"))
            if gpu is not None:
                values.append(tr("GPU %{percent}", percent=f"{gpu:.0f}"))
        self.setText(" · ".join(values))

    def stop(self):
        self.timer.stop()
        if self.metrics:
            self.metrics.close()
            self.metrics = None
        self.hide()
