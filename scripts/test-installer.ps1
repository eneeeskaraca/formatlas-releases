param([string]$Installer)

$ErrorActionPreference = 'Stop'
Push-Location (Split-Path -Parent $PSScriptRoot)
try {
    $version = (Get-Item -LiteralPath '.tmp\installed\Formatlas\Formatlas.exe').VersionInfo.ProductVersion
    if (!$Installer) { $Installer = "dist\Formatlas-$version-Setup.msi" }
    $compiler = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
    $sources = @('scripts\installer\Maintenance.cs', 'scripts\installer\Update.cs')
    foreach ($test in @('MaintenanceTests', 'UpdateTests')) {
        $out = Join-Path $PWD ".tmp\$test.exe"
        & $compiler /nologo /target:exe "/main:$test" /platform:x64 "/out:$out" @sources "tests\$test.cs"
        if ($LASTEXITCODE) { throw "Compilation failed for $test" }
        & $out $Installer $version
        if ($LASTEXITCODE) { throw "$test failed" }
    }
} finally {
    Pop-Location
}
