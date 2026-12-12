$ErrorActionPreference = 'Stop'
$cache = Join-Path (Split-Path -Parent $PSScriptRoot) '.tmp\caj2pdf'
$version = 'v0.8.1'
$name = "caj2pdf-$version-x86_64-pc-windows-msvc.zip"
$sha256 = '28e33cdbf637a3177f7c96a9408d9512d1f6b13a94fed7204c83e6464a515eb6'
$archive = Join-Path $cache $name
$engine = Join-Path $cache 'bin'
$executable = Join-Path $engine 'caj2pdf.exe'
$executableHash = '0f3d6f51b0e57128feda24104509672bb083e37282c65106d82856c26da77e04'
$notices = @('LICENSE', 'FONT-NOTICES.txt', 'THIRD-PARTY-NOTICES.txt')
$missingNotices = @($notices | Where-Object { -not (Test-Path -LiteralPath (Join-Path $engine $_) -PathType Leaf) })
if ($missingNotices.Count -eq 0 -and (Test-Path -LiteralPath $executable -PathType Leaf) `
    -and (Get-FileHash -LiteralPath $executable).Hash -eq $executableHash) {
    return $engine
}
New-Item -Path $cache -ItemType Directory -Force | Out-Null

if (-not (Test-Path -LiteralPath $archive) -or (Get-FileHash -LiteralPath $archive).Hash -ne $sha256) {
    $download = Join-Path $cache ("$name." + [guid]::NewGuid() + '.download')
    $ProgressPreference = 'SilentlyContinue'
    try {
        Invoke-WebRequest -UseBasicParsing `
            -Uri "https://github.com/rwv/caj2pdf-rust/releases/download/$version/$name" -OutFile $download
        if ((Get-FileHash -LiteralPath $download).Hash -ne $sha256) {
            throw 'CAJ dönüştürücü arşivinin doğrulama özeti eşleşmedi.'
        }
        Move-Item -LiteralPath $download -Destination $archive -Force
    } finally {
        if (Test-Path -LiteralPath $download) { Remove-Item -LiteralPath $download }
    }
}

Expand-Archive -LiteralPath $archive -DestinationPath $engine -Force
if (-not (Test-Path -LiteralPath $executable -PathType Leaf) -or (Get-FileHash -LiteralPath $executable).Hash -ne $executableHash) {
    throw 'CAJ dönüştürücüsünün Windows uygulaması doğrulanamadı.'
}
Write-Output $engine
