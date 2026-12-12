"""Own the complete process tree of a Windows conversion."""

import ctypes as ct
from ctypes import wintypes as win
from subprocess import Popen
from time import monotonic, sleep

from .i18n import tr


CREATE_SUSPENDED = 0x00000004
_KILL_ON_JOB_CLOSE = 0x2000
_EXTENDED_INFORMATION = 9
_BASIC_ACCOUNTING = 1
_SNAP_THREADS = 4
_SUSPEND_RESUME = 2
_kernel = ct.WinDLL("kernel32", use_last_error=True)


def _api(name, result, *arguments):
    function = getattr(_kernel, name)
    function.restype = result
    function.argtypes = arguments
    return function


class _Limits(ct.Structure):
    _fields_ = [
        ("process_time", ct.c_int64), ("job_time", ct.c_int64), ("flags", win.DWORD),
        ("minimum_working_set", ct.c_size_t), ("maximum_working_set", ct.c_size_t),
        ("process_limit", win.DWORD), ("affinity", ct.c_size_t), ("priority", win.DWORD), ("scheduling", win.DWORD),
    ]


class _ExtendedLimits(ct.Structure):
    _fields_ = [
        ("basic", _Limits), ("io", ct.c_uint64 * 6), ("process_memory", ct.c_size_t), ("job_memory", ct.c_size_t),
        ("peak_process_memory", ct.c_size_t), ("peak_job_memory", ct.c_size_t),
    ]


class _Accounting(ct.Structure):
    _fields_ = [
        ("times", ct.c_int64 * 4), ("page_faults", win.DWORD), ("processes", win.DWORD),
        ("active", win.DWORD), ("terminated", win.DWORD),
    ]


class _ThreadEntry(ct.Structure):
    _fields_ = [
        ("size", win.DWORD), ("usage", win.DWORD), ("thread_id", win.DWORD), ("owner_pid", win.DWORD),
        ("base_priority", win.LONG), ("priority_delta", win.LONG), ("flags", win.DWORD),
    ]


_create = _api("CreateJobObjectW", win.HANDLE, win.LPVOID, win.LPCWSTR)
_set = _api("SetInformationJobObject", win.BOOL, win.HANDLE, ct.c_int, win.LPVOID, win.DWORD)
_query = _api("QueryInformationJobObject", win.BOOL, win.HANDLE, ct.c_int, win.LPVOID, win.DWORD, win.LPVOID)
_assign = _api("AssignProcessToJobObject", win.BOOL, win.HANDLE, win.HANDLE)
_terminate = _api("TerminateJobObject", win.BOOL, win.HANDLE, win.UINT)
_close = _api("CloseHandle", win.BOOL, win.HANDLE)
_snapshot = _api("CreateToolhelp32Snapshot", win.HANDLE, win.DWORD, win.DWORD)
_first = _api("Thread32First", win.BOOL, win.HANDLE, ct.POINTER(_ThreadEntry))
_next = _api("Thread32Next", win.BOOL, win.HANDLE, ct.POINTER(_ThreadEntry))
_open_thread = _api("OpenThread", win.HANDLE, win.DWORD, win.BOOL, win.DWORD)
_resume = _api("ResumeThread", win.DWORD, win.HANDLE)


class ProcessJob:
    def __enter__(self):
        self.handle = _create(None, None)
        if not self.handle:
            raise ct.WinError(ct.get_last_error())
        limits = _ExtendedLimits()
        limits.basic.flags = _KILL_ON_JOB_CLOSE
        if not _set(self.handle, _EXTENDED_INFORMATION, ct.byref(limits), ct.sizeof(limits)):
            error = ct.WinError(ct.get_last_error())
            _close(self.handle)
            raise error
        return self

    def start(self, process: Popen):
        # Attach before lifting the primary thread's creation-time suspension.
        if not _assign(self.handle, int(process._handle)):
            raise ct.WinError(ct.get_last_error())
        snapshot = _snapshot(_SNAP_THREADS, 0)
        if not snapshot or snapshot == ct.c_void_p(-1).value:
            raise ct.WinError(ct.get_last_error())
        try:
            entry = _ThreadEntry(size=ct.sizeof(_ThreadEntry))
            found = _first(snapshot, ct.byref(entry))
            while found:
                if entry.owner_pid == process.pid:
                    thread = _open_thread(_SUSPEND_RESUME, False, entry.thread_id)
                    if not thread:
                        raise ct.WinError(ct.get_last_error())
                    try:
                        if _resume(thread) == 0xFFFFFFFF:
                            raise ct.WinError(ct.get_last_error())
                        return
                    finally:
                        _close(thread)
                entry.size = ct.sizeof(entry)
                found = _next(snapshot, ct.byref(entry))
            raise OSError(tr("Dönüştürücü işlemi başlatılamadı."))
        finally:
            _close(snapshot)

    def stop(self):
        accounting = _Accounting()
        if _query(self.handle, _BASIC_ACCOUNTING, ct.byref(accounting), ct.sizeof(accounting), None) and accounting.active:
            _terminate(self.handle, 1)
            deadline = monotonic() + 5
            while monotonic() < deadline:
                if not _query(self.handle, _BASIC_ACCOUNTING, ct.byref(accounting), ct.sizeof(accounting), None) or not accounting.active:
                    break
                sleep(0.02)

    def __exit__(self, *_):
        _close(self.handle)
