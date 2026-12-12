"""Local Word export through Microsoft Word or LibreOffice."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from time import monotonic
from typing import Callable

from .i18n import tr


class OfficeError(Exception):
    """The office document could not be exported."""


class OfficeCancelled(OfficeError):
    """The user stopped the office export."""


_WORD_EXPORT = r"""
$ErrorActionPreference = 'Stop'
Add-Type -ReferencedAssemblies 'Microsoft.CSharp' -TypeDefinition @"
public static class FormatlasWord {
    public static object Open(dynamic documents, string source, string password) {
        return documents.Open(FileName: source, ConfirmConversions: false, ReadOnly: true,
            AddToRecentFiles: false, PasswordDocument: password, Visible: false, NoEncodingDialog: true);
    }

    public static void Save(dynamic document, string target) {
        if (target.EndsWith(".pdf")) {
            document.ExportAsFixedFormat(target, 17, false);
        } else {
            document.SaveAs2(FileName: target, FileFormat: 0, AddToRecentFiles: false);
        }
    }
}
"@
$before = @(Get-Process -Name WINWORD -ErrorAction SilentlyContinue).Id
$word = New-Object -ComObject Word.Application
$document = $null
$owned = $false
$security = $null
$alerts = $null
$linkUpdates = $null
$doNotSave = 0
try {
    $newProcess = @(Get-Process -Name WINWORD -ErrorAction SilentlyContinue |
        Where-Object { $_.Id -notin $before })
    if ($newProcess.Count -ne 1 -or $word.Documents.Count -ne 0) {
        throw 'Word could not start an isolated document session.'
    }
    $wordProcess = Get-CimInstance -ClassName Win32_Process -Filter "ProcessId=$($newProcess[0].Id)" -Property CommandLine
    if ($wordProcess.CommandLine -notmatch '\s/Automation\s+-Embedding(?:\s|$)') {
        throw 'The new Word process does not belong to an automation session.'
    }
    $owned = $true
    $identity = "$($newProcess[0].Id) $($newProcess[0].StartTime.ToFileTimeUtc())"
    [IO.File]::WriteAllText($env:FORMATLAS_OFFICE_PROCESS, $identity)
    $security = $word.AutomationSecurity
    $alerts = $word.DisplayAlerts
    $linkUpdates = $word.Options.UpdateLinksAtOpen
    $word.Visible = $false
    $word.DisplayAlerts = 0
    $word.AutomationSecurity = 3
    $word.Options.UpdateLinksAtOpen = $false
    $password = $env:FORMATLAS_OFFICE_PASSWORD
    if ([string]::IsNullOrEmpty($password)) { $password = [guid]::NewGuid().ToString() }
    $document = [FormatlasWord]::Open($word.Documents, $env:FORMATLAS_OFFICE_SOURCE, $password)
    [FormatlasWord]::Save($document, $env:FORMATLAS_OFFICE_OUTPUT)
} finally {
    try {
        if ($null -ne $document) {
            try { $document.Close([ref]$doNotSave) } finally {
                [void][Runtime.InteropServices.Marshal]::FinalReleaseComObject($document)
            }
        }
    } finally {
        try {
            if ($owned) {
                try {
                    if ($null -ne $security) { $word.AutomationSecurity = $security }
                    if ($null -ne $alerts) { $word.DisplayAlerts = $alerts }
                    if ($null -ne $linkUpdates) { $word.Options.UpdateLinksAtOpen = $linkUpdates }
                } finally { $word.Quit([ref]$doNotSave) }
            }
        } finally {
            [void][Runtime.InteropServices.Marshal]::FinalReleaseComObject($word)
        }
    }
}
"""


def _libreoffice() -> Path | None:
    executable = shutil.which("soffice.com") if os.name == "nt" else None
    executable = executable or shutil.which("soffice")
    if executable:
        return Path(executable)
    if os.name == "nt":
        for variable in ("ProgramFiles", "ProgramFiles(x86)"):
            directory = os.environ.get(variable)
            if directory:
                base = Path(directory) / "LibreOffice/program"
                for name in ("soffice.com", "soffice.exe"):
                    if (path := base / name).is_file():
                        return path
    return None


def _word_registered() -> bool:
    if os.name != "nt":
        return False
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, r"Word.Application\CLSID"):
            return True
    except OSError:
        return False


def _stop_owned_word(identity: Path) -> None:
    """Terminate the exact process started by this job if Word is blocked."""
    try:
        pid, started = map(int, identity.read_text(encoding="utf-8").split())
    except (OSError, ValueError):
        return
    import ctypes
    from ctypes import wintypes

    api = ctypes.windll.kernel32
    api.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    api.OpenProcess.restype = wintypes.HANDLE
    api.GetProcessTimes.argtypes = (wintypes.HANDLE, *([ctypes.POINTER(wintypes.FILETIME)] * 4))
    api.GetProcessTimes.restype = wintypes.BOOL
    api.TerminateProcess.argtypes = (wintypes.HANDLE, wintypes.UINT)
    api.TerminateProcess.restype = wintypes.BOOL
    api.CloseHandle.argtypes = (wintypes.HANDLE,)
    handle = api.OpenProcess(0x1001, False, pid)
    if not handle:
        return
    try:
        times = [wintypes.FILETIME() for _ in range(4)]
        if api.GetProcessTimes(handle, *(ctypes.byref(item) for item in times)):
            creation = (times[0].dwHighDateTime << 32) | times[0].dwLowDateTime
            if creation == started:
                api.TerminateProcess(handle, 1)
    finally:
        api.CloseHandle(handle)


def export_word(source: Path, output: Path, *, password: str | None = None, cancelled: Callable[[], bool] = lambda: False) -> None:
    if cancelled():
        raise OfficeCancelled(tr("Belge dönüşümü durduruldu."))
    if output.suffix not in (".pdf", ".doc"):
        raise OfficeError(tr("Word çıktısı için PDF veya DOC biçimi seçin."))

    identity = None
    env = os.environ.copy()
    if _word_registered():
        powershell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
        command = [str(powershell), "-NoProfile", "-NonInteractive", "-Command", _WORD_EXPORT]
        identity = output.parent / "word-process.txt"
        env.update({
            "FORMATLAS_OFFICE_SOURCE": str(source), "FORMATLAS_OFFICE_OUTPUT": str(output),
            "FORMATLAS_OFFICE_PROCESS": str(identity), "FORMATLAS_OFFICE_PASSWORD": password or "",
        })
        label = "Microsoft Word"
    else:
        executable = _libreoffice()
        if executable is None:
            raise OfficeError(tr("Bu dönüşüm için Microsoft Word veya LibreOffice kurulu olmalı."))
        if password:
            raise OfficeError(tr("Parolalı Word belgelerini dönüştürmek için Microsoft Word gerekir."))
        fmt = "pdf:writer_pdf_Export" if output.suffix == ".pdf" else "doc:MS Word 97"
        command = [
            str(executable), f"-env:UserInstallation={(output.parent / 'lo-profile').as_uri()}",
            "--headless", "--convert-to", fmt, "--outdir", str(output.parent), str(source),
        ]
        label = "LibreOffice"

    started = monotonic()
    try:
        with subprocess.Popen(
            command, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, env=env,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ) as process:
            try:
                while True:
                    try:
                        _, errors = process.communicate(timeout=0.25)
                        break
                    except subprocess.TimeoutExpired:
                        elapsed = monotonic() - started
                        if cancelled() and (identity is None or identity.is_file() or elapsed > 30):
                            raise OfficeCancelled(tr("Belge dönüşümü durduruldu."))
                        if elapsed > 180:
                            raise OfficeError(tr("{label} dosyayı zamanında kaydedemedi.", label=label))
            finally:
                if process.poll() is None:
                    if identity is not None:
                        _stop_owned_word(identity)
                    process.kill()
                    process.wait()
    except OSError as error:
        raise OfficeError(tr("{label} başlatılamadı. {error}", label=label, error=error)) from error
    if cancelled():
        raise OfficeCancelled(tr("Belge dönüşümü durduruldu."))
    if process.returncode != 0 or not output.is_file() or not output.stat().st_size:
        if identity is not None:
            _stop_owned_word(identity)
        details = errors.decode(errors="replace").strip()[:500]
        message = tr("{label} {extension} dosyasını oluşturamadı.", label=label, extension=output.suffix.upper())
        raise OfficeError(f"{message}\n{details}" if details else message)
