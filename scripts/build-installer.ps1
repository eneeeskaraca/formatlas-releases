param([string]$WixDir = '.tmp\wix314')
$ErrorActionPreference = 'Stop'
Push-Location (Split-Path -Parent $PSScriptRoot)
try {
    $version = (Get-Item -LiteralPath '.tmp\installed\Formatlas\Formatlas.exe').VersionInfo.ProductVersion
    if ($version -notmatch '^\d+\.\d+\.\d+$') { throw 'Run build.ps1 -Installed first.' }
    & .\.venv\Scripts\python.exe scripts\installer\render.py
    if ($LASTEXITCODE) { throw 'Installer branding failed.' }
    $obj = @('.tmp\installed\Formatlas.wixobj', '.tmp\installed\Runtime.wixobj')
    & (Join-Path $WixDir 'candle.exe') -nologo -arch x64 "-dVersion=$version" -out '.tmp\installed\' scripts\Formatlas.wxs .tmp\installed\Runtime.wxs
    if ($LASTEXITCODE) { throw 'Installer compilation failed.' }
    & (Join-Path $WixDir 'light.exe') -nologo -sice:ICE91 -ext WixUIExtension -cultures:tr-tr -loc scripts\installer\tr-tr.wxl -spdb -out "dist\Formatlas-$version-Setup.msi" @obj
    if ($LASTEXITCODE) { throw 'Installer creation failed.' }
} finally {
    Pop-Location
}
