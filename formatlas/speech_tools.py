"""Local Windows speech synthesis and PCM WAV publication."""

from __future__ import annotations

import base64
import json
import os
import tempfile
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .converter import _publish
from .i18n import tr
from .local_tools import ToolCancelled, ToolError, run_local_tool


_SPEECH_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)

if ($env:FORMATLAS_SPEECH_MODE -eq 'list') {
    $voices = @()
    try {
        $type = [Windows.Media.SpeechSynthesis.SpeechSynthesizer, Windows.Media.SpeechSynthesis, ContentType=WindowsRuntime]
        $voices += @($type::AllVoices | ForEach-Object {
            @{ backend = 'windows'; key = $_.Id; name = $_.DisplayName; language = $_.Language }
        })
    } catch { }
    try {
        Add-Type -AssemblyName System.Speech
        $synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
        try {
            $voices += @($synth.GetInstalledVoices() | Where-Object Enabled | ForEach-Object {
                @{ backend = 'desktop'; key = $_.VoiceInfo.Name; name = $_.VoiceInfo.Name; language = $_.VoiceInfo.Culture.Name }
            })
        } finally { $synth.Dispose() }
    } catch { }
    [Console]::WriteLine('FORMATLAS_VOICES ' + (ConvertTo-Json -Compress -InputObject $voices))
    exit
}

$job = [IO.File]::ReadAllText($env:FORMATLAS_SPEECH_CONFIG, [Text.Encoding]::UTF8) | ConvertFrom-Json
$folder = [IO.Path]::GetDirectoryName($env:FORMATLAS_SPEECH_CONFIG)
$chunks = @($job.chunks)
if ($job.voice.backend -eq 'windows') {
    Add-Type -AssemblyName System.Runtime.WindowsRuntime
    $voiceClass = [Windows.Media.SpeechSynthesis.SpeechSynthesizer, Windows.Media.SpeechSynthesis, ContentType=WindowsRuntime]
    $resultType = [Windows.Media.SpeechSynthesis.SpeechSynthesisStream, Windows.Media.SpeechSynthesis, ContentType=WindowsRuntime]
    $asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
        $_.Name -eq 'AsTask' -and $_.IsGenericMethodDefinition -and $_.GetParameters().Length -eq 1 -and
        $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
    } | Select-Object -First 1
    $awaitStream = $asTask.MakeGenericMethod($resultType)
    $synth = New-Object $voiceClass.FullName
    try {
        $selected = $voiceClass::AllVoices | Where-Object Id -eq $job.voice.key | Select-Object -First 1
        if ($null -eq $selected) { throw 'The selected Windows voice is not installed.' }
        $synth.Voice = $selected
        $synth.Options.SpeakingRate = [double]$job.rate
        $synth.Options.AudioVolume = [double]$job.volume / 100
        for ($index = 0; $index -lt $chunks.Length; $index++) {
            $operation = $synth.SynthesizeTextToStreamAsync([string]$chunks[$index])
            $task = $awaitStream.Invoke($null, @($operation))
            $wave = $task.GetAwaiter().GetResult()
            $reader = [System.IO.WindowsRuntimeStreamExtensions]::AsStreamForRead($wave)
            try {
                $file = [IO.File]::Create((Join-Path $folder ('chunk-{0:D6}.wav' -f $index)))
                try { $reader.CopyTo($file) } finally { $file.Dispose() }
            } finally { $reader.Dispose() }
            [Console]::WriteLine('FORMATLAS_CHUNK ' + ($index + 1))
        }
    } finally { $synth.Dispose() }
} else {
    Add-Type -AssemblyName System.Speech
    $synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
    try {
        $synth.SelectVoice([string]$job.voice.key)
        $synth.Rate = [int][Math]::Round(10 * [Math]::Log([double]$job.rate, 2))
        $synth.Volume = [int]$job.volume
        for ($index = 0; $index -lt $chunks.Length; $index++) {
            $synth.SetOutputToWaveFile((Join-Path $folder ('chunk-{0:D6}.wav' -f $index)))
            try { $synth.Speak([string]$chunks[$index]) } finally { $synth.SetOutputToNull() }
            [Console]::WriteLine('FORMATLAS_CHUNK ' + ($index + 1))
        }
    } finally { $synth.Dispose() }
}
"""


class SpeechError(Exception):
    """Text or the local speech engine could not be processed."""


class SpeechCancelled(SpeechError):
    """The user stopped speech synthesis."""


@dataclass(frozen=True)
class SpeechVoice:
    backend: str
    key: str
    name: str
    language: str


@dataclass(frozen=True)
class SpeechOptions:
    voice: SpeechVoice
    rate: float = 1
    volume: int = 100

    def __post_init__(self):
        if self.voice.backend not in ("windows", "desktop") or not self.voice.key:
            raise SpeechError(tr("Kurulu bir Windows sesi seçin."))
        if not 0.5 <= self.rate <= 2 or not 0 <= self.volume <= 100:
            raise SpeechError(tr("Okuma hızı 0,5× ile 2× ve ses seviyesi %0 ile %100 arasında olmalı."))


def _powershell() -> list[str]:
    if os.name != "nt" or not (root := os.environ.get("SystemRoot")):
        raise SpeechError(tr("Seslendirme için Windows ses sentezleyicisi gerekir."))
    path = Path(root) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    encoded = base64.b64encode(_SPEECH_SCRIPT.encode("utf-16-le")).decode("ascii")
    return [str(path), "-NoLogo", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded]


def installed_voices(cancelled: Callable[[], bool] = lambda: False) -> list[SpeechVoice]:
    with tempfile.TemporaryDirectory(prefix="formatlas-voices-") as temp:
        try:
            output = run_local_tool(_powershell(), Path(temp) / "voices.log",
                                    env=dict(os.environ, FORMATLAS_SPEECH_MODE="list"), timeout=20, cancelled=cancelled)
        except ToolCancelled as error:
            raise SpeechCancelled(str(error)) from error
        except ToolError as error:
            raise SpeechError(tr("Windows sesleri okunamadı. {error}", error=error)) from error
    try:
        line = next(line for line in output.splitlines() if line.startswith("FORMATLAS_VOICES "))
        voices = [SpeechVoice(**entry) for entry in json.loads(line.partition(" ")[2])]
    except (StopIteration, ValueError, TypeError) as error:
        raise SpeechError(tr("Windows ses listesi okunamadı.")) from error
    return sorted(voices, key=lambda voice: (voice.language != "tr-TR", voice.language, voice.name))


def read_speech_text(source: Path) -> str:
    raw = source.read_bytes()
    try:
        if raw.startswith((b"\xff\xfe\x00\x00", b"\x00\x00\xfe\xff")):
            text = raw.decode("utf-32")
        elif raw.startswith((b"\xff\xfe", b"\xfe\xff")):
            text = raw.decode("utf-16")
        else:
            try:
                text = raw.decode("utf-8-sig")
            except UnicodeDecodeError:
                text = raw.decode("cp1254")
    except UnicodeDecodeError as error:
        raise SpeechError(tr("Metin dosyasının kodlaması okunamadı.")) from error
    return text


def _speech_chunks(text: str, limit: int = 3000) -> list[str]:
    chunks = []
    start = 0
    while len(text) - start > limit:
        stop = start + limit
        boundary = max(text.rfind("\n", start, stop), text.rfind(". ", start, stop) + 1)
        if boundary < start + limit // 2:
            boundary = text.rfind(" ", start, stop)
        end = boundary if boundary > start else stop
        if part := text[start:end].strip():
            chunks.append(part)
        start = end
    if part := text[start:].strip():
        chunks.append(part)
    return chunks


def synthesize_speech(
    text: str, destination: Path, stem: str, options: SpeechOptions, *,
    cancelled: Callable[[], bool] = lambda: False, progress: Callable[[float], None] = lambda _: None,
) -> Path:
    if cancelled():
        raise SpeechCancelled(tr("Seslendirme durduruldu."))
    if not text.strip() or "\0" in text:
        raise SpeechError(tr("Seslendirilecek geçerli bir metin girin."))
    if not stem or Path(stem).name != stem or any(char in stem for char in '/\\:*?"<>|'):
        raise SpeechError(tr("Geçerli bir ses dosyası adı seçin."))
    chunks = _speech_chunks(text)
    destination = destination.expanduser().resolve()
    destination.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination, prefix=".formatlas-ses-") as temp:
        stage = Path(temp)
        config = stage / "speech.json"
        config.write_text(json.dumps({"voice": {"key": options.voice.key, "backend": options.voice.backend},
                                      "rate": options.rate, "volume": options.volume, "chunks": chunks}, ensure_ascii=False), encoding="utf-8")

        def report(line: str):
            kind, _, count = line.partition(" ")
            if kind == "FORMATLAS_CHUNK" and count.isdecimal():
                progress(0.9 * int(count) / len(chunks))

        try:
            run_local_tool(_powershell(), stage / "speech.log", cancelled=cancelled, on_line=report,
                           env=dict(os.environ, FORMATLAS_SPEECH_MODE="speech", FORMATLAS_SPEECH_CONFIG=str(config)))
        except ToolCancelled as error:
            raise SpeechCancelled(str(error)) from error
        except ToolError as error:
            raise SpeechError(tr("Metin seslendirilemedi. {error}", error=error)) from error

        output = stage / "audio.wav"
        signature = None
        try:
            with wave.open(str(output), "wb") as combined:
                for index in range(len(chunks)):
                    with wave.open(str(stage / f"chunk-{index:06d}.wav"), "rb") as part:
                        fmt = part.getnchannels(), part.getsampwidth(), part.getframerate()
                        if signature is None:
                            signature = fmt
                            combined.setnchannels(fmt[0])
                            combined.setsampwidth(fmt[1])
                            combined.setframerate(fmt[2])
                        if fmt != signature or not part.getnframes():
                            raise SpeechError(tr("Windows sesi geçerli bir PCM ses parçası oluşturmadı."))
                        if (combined.getnframes() + part.getnframes()) * fmt[0] * fmt[1] > 0xFFFFFFFF - 36:
                            raise SpeechError(tr("Ses standart WAV dosya boyutu sınırını aşıyor. Metni ayrı dosyalara bölün."))
                        while data := part.readframes(65_536):
                            if cancelled():
                                raise SpeechCancelled(tr("Seslendirme durduruldu."))
                            combined.writeframesraw(data)
                    progress(0.9 + 0.09 * (index + 1) / len(chunks))
        except (OSError, EOFError, wave.Error) as error:
            raise SpeechError(tr("WAV çıktısı kaydedilemedi. {error}", error=error)) from error
        if cancelled():
            raise SpeechCancelled(tr("Seslendirme durduruldu."))
        result = _publish(output, destination, stem, ".wav")
    progress(1)
    return result
