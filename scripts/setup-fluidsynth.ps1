$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$toolRoot = Join-Path $projectRoot '.tools\Formatlas-FluidSynth'
$release = 'fluidsynth-v2.6.3-win10-x64-cpp11'
$archive = Join-Path $toolRoot "$release.zip"
$archiveHash = '5522023a247de0e7d27c7678733d5abe7a591ef3b5fa400a520b8b50e0ae3791'
$engine = Join-Path $toolRoot "$release\bin\fluidsynth.exe"
$engineHash = 'a5b9510d73140a31d7d8126858e34151630341f7d38f79b984395c106fba8430'
if ((Test-Path -LiteralPath $engine -PathType Leaf) -and (Get-FileHash -LiteralPath $engine).Hash -eq $engineHash) {
    Write-Output $engine
    return
}

New-Item -ItemType Directory -Path $toolRoot -Force | Out-Null
if (-not (Test-Path -LiteralPath $archive -PathType Leaf) -or (Get-FileHash -LiteralPath $archive).Hash -ne $archiveHash) {
    $download = "$archive.$([guid]::NewGuid()).download"
    $downloadUrl = "https://github.com/FluidSynth/fluidsynth/releases/download/v2.6.3/$release.zip"
    try {
        & curl.exe --retry 3 --retry-all-errors --fail --location --silent --show-error --output $download $downloadUrl
        if ($LASTEXITCODE -ne 0 -or (Get-FileHash -LiteralPath $download).Hash -ne $archiveHash) {
            throw 'FluidSynth arşivi doğrulanamadı.'
        }
        Move-Item -LiteralPath $download -Destination $archive -Force
    } finally {
        if (Test-Path -LiteralPath $download) { Remove-Item -LiteralPath $download }
    }
}
Expand-Archive -LiteralPath $archive -DestinationPath $toolRoot -Force
if ((Get-FileHash -LiteralPath $engine).Hash -ne $engineHash) {
    throw 'FluidSynth uygulaması doğrulanamadı.'
}
Write-Output $engine
