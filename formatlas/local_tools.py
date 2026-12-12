"""Run a local converter with cancellable progress and bounded diagnostics."""

from __future__ import annotations

import os
import subprocess
from collections import deque
from contextlib import nullcontext
from pathlib import Path
from time import monotonic
from typing import Callable

from .i18n import tr


class ToolError(Exception):
    """A local tool failed."""


class ToolCancelled(ToolError):
    """The caller cancelled a local tool."""


def run_local_tool(
    command: list[str], log: Path, *, env: dict[str, str] | None = None,
    cancelled: Callable[[], bool] = lambda: False, on_line: Callable[[str], None] = lambda _: None,
    timeout: float | None = None,
) -> str:
    if cancelled():
        raise ToolCancelled(tr("İşlem durduruldu."))
    lines: deque[str] = deque(maxlen=32)
    deadline = monotonic() + timeout if timeout is not None else None
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    job_context = nullcontext()
    if os.name == "nt":
        from .windows_process_job import CREATE_SUSPENDED, ProcessJob

        job_context = ProcessJob()
        flags |= CREATE_SUSPENDED
    try:
        with log.open("wb") as writer, log.open("rb") as reader, job_context as job, subprocess.Popen(
            command, cwd=log.parent, env=env, stdout=writer, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
            creationflags=flags,
        ) as process:
            unfinished = b""
            try:
                if job is not None:
                    job.start(process)
                while True:
                    if cancelled():
                        raise ToolCancelled(tr("İşlem durduruldu."))
                    try:
                        process.wait(timeout=0.15)
                    except subprocess.TimeoutExpired:
                        if deadline is not None and monotonic() >= deadline:
                            raise ToolError(tr("İşlem zamanında tamamlanamadı."))
                    while raw := reader.read(65_536):
                        chunks = (unfinished + raw).replace(b"\r\n", b"\n").replace(b"\r", b"\n").split(b"\n")
                        unfinished = chunks.pop()[-131_072:]
                        for part in chunks:
                            line = part.decode("utf-8", errors="replace").strip()
                            lines.append(line)
                            on_line(line)
                    if process.returncode is not None:
                        break
                if unfinished:
                    lines.append(unfinished.decode("utf-8", errors="replace").strip())
            finally:
                if job is not None:
                    job.stop()
                process.poll()
                if process.returncode is None:
                    process.kill()
                    process.wait()
    except OSError as error:
        raise ToolError(str(error)) from error
    if cancelled():
        raise ToolCancelled(tr("İşlem durduruldu."))
    output = "\n".join(line for line in lines if line)
    if process.returncode:
        raise ToolError(output[-1100:] or tr("İşlem hata koduyla kapandı ({code}).", code=process.returncode))
    return output
