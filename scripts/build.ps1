param([switch]$ReleaseArchive, [switch]$Installed)

$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
Push-Location $projectRoot
$originalPath = $env:PATH
$originalConfigDir = $env:PYINSTALLER_CONFIG_DIR
try {
    $pythonExe = Join-Path $projectRoot '.venv\Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $pythonExe)) {
        throw 'Önce sanal ortamı oluşturun ve requirements-dev.txt bağımlılıklarını kurun.'
    }
    # Başka uygulamaların PATH üzerindeki ICU/Qt DLL'leri pakete karışmasın.
    $basePython = (& $pythonExe -c 'import sys; print(sys.base_prefix)').Trim()
    $version = (& $pythonExe -c 'from formatlas import __version__; print(__version__)').Trim()
    if ($version -notmatch '^\d+\.\d+\.\d+$') { throw 'Geçersiz sürüm numarası.' }
    if ($ReleaseArchive) {
        $pythonPlatform = & $pythonExe -c 'import sysconfig; print(sysconfig.get_platform())'
        if ($LASTEXITCODE -ne 0 -or $pythonPlatform -ne 'win-amd64') {
            throw 'Sürüm arşivi için Windows x64 Python gerekir.'
        }
    }
    $mode = if ($Installed) { '--onedir' } else { '--onefile' }
    $outputRoot = if ($Installed) { Join-Path $projectRoot '.tmp\installed' } else { Join-Path $projectRoot '.tmp\portable' }
    $distribution = Join-Path $projectRoot 'dist'
    New-Item -ItemType Directory -Path $outputRoot, $distribution -Force | Out-Null
    $versionFile = Join-Path $outputRoot 'version.txt'
    $fileVersion = $version.Replace('.', ',') + ',0'
    @"
VSVersionInfo(
    ffi=FixedFileInfo(filevers=($fileVersion), prodvers=($fileVersion), fileType=1),
    kids=[
        StringFileInfo([StringTable('041f04b0', [
            StringStruct('CompanyName', 'Enes Karaca'),
            StringStruct('FileDescription', 'Formatlas'),
            StringStruct('FileVersion', '$version'),
            StringStruct('InternalName', 'Formatlas'),
            StringStruct('OriginalFilename', 'Formatlas.exe'),
            StringStruct('ProductName', 'Formatlas'),
            StringStruct('ProductVersion', '$version')
        ])]),
        VarFileInfo([VarStruct('Translation', [1055, 1200])])
    ]
)
"@ | Set-Content -LiteralPath $versionFile -Encoding UTF8
    $cajEngine = & (Join-Path $PSScriptRoot 'fetch-caj2pdf.ps1')
    $ffmpegDirectory = & (Join-Path $PSScriptRoot 'fetch-ffmpeg.ps1')
    $env:PATH = @((Split-Path -Parent $pythonExe), $basePython, (Join-Path $basePython 'DLLs'), (Join-Path $env:SystemRoot 'System32'), $env:SystemRoot) -join ';'
    $env:PYINSTALLER_CONFIG_DIR = Join-Path $projectRoot '.tmp\pyinstaller'
    $buildOptions = @(
        '--noconfirm', '--clean', '--windowed', $mode, '--version-file', $versionFile,
        '--name', 'Formatlas', '--distpath', $outputRoot,
        '--icon', 'formatlas/assets/formatlas.ico',
        '--add-data', 'formatlas/assets:formatlas/assets',
        '--add-data', "${cajEngine}:formatlas/tools/caj2pdf",
        '--add-data', "${ffmpegDirectory}/bin/ffmpeg.exe:formatlas/tools/ffmpeg/bin",
        '--add-data', "${ffmpegDirectory}/bin/ffprobe.exe:formatlas/tools/ffmpeg/bin",
        '--add-data', "${ffmpegDirectory}/bin/ffplay.exe:formatlas/tools/ffmpeg/bin",
        '--add-data', "${ffmpegDirectory}/LICENSE:formatlas/tools/ffmpeg",
        '--add-data', "${ffmpegDirectory}/README.txt:formatlas/tools/ffmpeg",
        '--collect-all', 'pillow_heif', '--collect-binaries', 'rawpy', '--collect-all', 'yt_dlp', '--collect-all', 'yt_dlp_ejs',
        '--collect-all', 'pikepdf',
        '--collect-data', 'magika', '--copy-metadata', 'markitdown',
        '--copy-metadata', 'Pillow', '--copy-metadata', 'pillow-heif', '--copy-metadata', 'rawpy',
        '--copy-metadata', 'PySide6-Essentials', '--copy-metadata', 'PySide6-Addons', '--copy-metadata', 'shiboken6',
        '--copy-metadata', 'vtracer', '--copy-metadata', 'yt-dlp', '--copy-metadata', 'yt-dlp-ejs',
        '--copy-metadata', 'pikepdf', '--copy-metadata', 'reportlab',
        '--exclude-module', 'tkinter', '--exclude-module', 'PySide6.QtQml', '--exclude-module', 'PySide6.QtQuick',
        'launch.py'
    )
    & $pythonExe -m PyInstaller @buildOptions
    if ($LASTEXITCODE -ne 0) { throw 'EXE paketi oluşturulamadı.' }
    if ($Installed) {
        $package = Join-Path $outputRoot 'Formatlas'
        & (Join-Path $PSScriptRoot 'installer\build-maintenance.ps1') -Package $package
        $installedArgs = @($package, $ffmpegDirectory, $cajEngine)
        if ($ReleaseArchive) { $installedArgs += Join-Path $distribution "Formatlas-$version-windows-x64.zip" }
        & $pythonExe (Join-Path $PSScriptRoot 'installed_files.py') @installedArgs
        if ($LASTEXITCODE) { throw 'Installed files verification failed.' }
        return
    }
    $builtExe = Join-Path $outputRoot 'Formatlas.exe'
    $targetExe = Join-Path $distribution 'Formatlas.exe'
    $packageArgs = @($builtExe, $ffmpegDirectory, $cajEngine, $targetExe)
    if ($ReleaseArchive) {
        $archivePath = Join-Path $distribution "Formatlas-$version-windows-x64.zip"
        $packageArgs += $archivePath
    }
    & $pythonExe (Join-Path $PSScriptRoot 'package_windows.py') @packageArgs
    if ($LASTEXITCODE -ne 0) { throw 'Windows paketi doğrulanamadı veya kaydedilemedi.' }
    Write-Output "Hazır: $targetExe"
    if ($ReleaseArchive) { Write-Output "Güncelleme paketi: $archivePath" }
} finally {
    $env:PATH = $originalPath
    $env:PYINSTALLER_CONFIG_DIR = $originalConfigDir
    Pop-Location
}
