$ErrorActionPreference = 'Stop'
$project = Split-Path -Parent $PSScriptRoot
$engine = Join-Path $project '.tools\Formatlas-Demucs'
$enginePython = Join-Path $engine 'Scripts\python.exe'
if (-not (Test-Path -LiteralPath $enginePython)) {
    py -3.12 -m venv $engine
    if ($LASTEXITCODE -ne 0) { throw 'Vokal ayırma için Python 3.12 x64 ortamı oluşturulamadı.' }
}

& $enginePython -m pip install 'torch==2.8.0+cpu' 'torchaudio==2.8.0+cpu' --index-url 'https://download.pytorch.org/whl/cpu'
if ($LASTEXITCODE -ne 0) { throw 'PyTorch bileşenleri kurulamadı.' }
& $enginePython -m pip install 'demucs==4.0.1' 'soundfile==0.13.1' 'numpy==2.5.5'
if ($LASTEXITCODE -ne 0) { throw 'Demucs bileşenleri kurulamadı.' }
& $enginePython -m pip check
if ($LASTEXITCODE -ne 0) { throw 'Vokal ayırma bileşenlerinin bağımlılıkları tutarsız.' }

$models = Join-Path $engine 'models'
New-Item -ItemType Directory -Path $models -Force | Out-Null
$weightName = '955717e8-8726e21a.th'
$expectedHash = '8726e21a993978c7ba086d3872e7608d7d5bfca646ca4aca459ffda844faa8b4'
$model = Join-Path $models $weightName
if (-not (Test-Path -LiteralPath $model) -or (Get-FileHash -LiteralPath $model -Algorithm SHA256).Hash -ne $expectedHash) {
    $download = Join-Path $models ([System.IO.Path]::GetRandomFileName() + '.download')
    $previousProgress = $ProgressPreference
    try {
        $ProgressPreference = 'SilentlyContinue'
        Invoke-WebRequest -UseBasicParsing -Uri "https://dl.fbaipublicfiles.com/demucs/hybrid_transformer/$weightName" -OutFile $download
        if ((Get-FileHash -LiteralPath $download -Algorithm SHA256).Hash -ne $expectedHash) {
            throw 'İndirilen Demucs modeli doğrulanamadı.'
        }
        Move-Item -LiteralPath $download -Destination $model -Force
    } finally {
        $ProgressPreference = $previousProgress
        if (Test-Path -LiteralPath $download) { Remove-Item -LiteralPath $download }
    }
}
Write-Output "Vokal ayırma hazır. $engine"
