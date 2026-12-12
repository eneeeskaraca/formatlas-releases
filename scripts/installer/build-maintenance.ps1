param([Parameter(Mandatory=$true)][string]$Package)
$ErrorActionPreference = 'Stop'
$compiler = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
$target = Join-Path $Package '_internal\FormatlasMaintenance.exe'
& $compiler /nologo /target:winexe /platform:x64 /optimize+ "/out:$target" (Join-Path $PSScriptRoot 'Maintenance.cs') (Join-Path $PSScriptRoot 'Update.cs')
if ($LASTEXITCODE) { throw 'Maintenance tool compilation failed.' }
