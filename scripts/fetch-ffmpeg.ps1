$ErrorActionPreference = 'Stop'
$cache = Join-Path (Split-Path -Parent $PSScriptRoot) '.tmp\ffmpeg'
$release = 'ffmpeg-9.1-full_build'
$directory = Join-Path $cache $release
$archive = Join-Path $cache "$release.7z"
$archiveHash = '1A86F2C8B51B4990AE9A0B0F8BD4F345F5C79389D293AC3FDA128A58EC507B16'
$files = @{
    'bin/ffmpeg.exe' = '3AB4A9C404504EBFF6662D6A48661DB952F88EE7FB7D5949A711CAD7A763B2CF'
    'bin/ffprobe.exe' = 'FF181A5B52664AAE7A9F673C3A718440706B33511E8A3E38064FF4F21F1A7BED'
    'bin/ffplay.exe' = '35FA7C57B0C9E7FE64991F70DFF52C5A273FCE47D0FC329E7820362108590700'
    'LICENSE' = '8CEB4B9EE5ADEDDE47B31E975C1D90C73AD27B6B165A1DCD80C7C545EB65B903'
    'README.txt' = '25B75C3AB76C07DDABC1D2312543B1D1795B1F745B349DB4C18E58A77E448EC8'
}

function Test-FfmpegFiles {
    foreach ($name in $files.Keys) {
        $path = Join-Path $directory $name
        if (-not (Test-Path -LiteralPath $path -PathType Leaf) -or (Get-FileHash -LiteralPath $path).Hash -ne $files[$name]) {
            return $false
        }
    }
    return $true
}

if (Test-FfmpegFiles) { return $directory }
New-Item -Path $cache -ItemType Directory -Force | Out-Null

if (-not (Test-Path -LiteralPath $archive -PathType Leaf) -or (Get-FileHash -LiteralPath $archive).Hash -ne $archiveHash) {
    $download = $archive + '.' + [guid]::NewGuid().ToString('N') + '.download'
    $ProgressPreference = 'SilentlyContinue'
    try {
        Invoke-WebRequest -UseBasicParsing `
            -Uri "https://github.com/GyanD/codexffmpeg/releases/download/9.1/$release.7z" -OutFile $download
        if ((Get-FileHash -LiteralPath $download).Hash -ne $archiveHash) {
            throw 'FFmpeg arşivinin doğrulama özeti eşleşmedi.'
        }
        Move-Item -LiteralPath $download -Destination $archive -Force
    } finally {
        if (Test-Path -LiteralPath $download -PathType Leaf) { Remove-Item -LiteralPath $download }
    }
}

$members = @($files.Keys | ForEach-Object { "$release/$_" })
& tar.exe -xf $archive -C $cache @members
if ($LASTEXITCODE -ne 0 -or -not (Test-FfmpegFiles)) {
    throw 'FFmpeg araçları arşivden doğrulanarak çıkarılamadı.'
}

return $directory
