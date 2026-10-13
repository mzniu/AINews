# Stage only ffmpeg.exe + ffprobe.exe into bundle-resources/ffmpeg (Gyan essentials).
param(
    [Parameter(Mandatory = $true)]
    [string]$BundleRoot,
    [switch]$Force
)

$ErrorActionPreference = "Stop"

$Dst = Join-Path $BundleRoot "ffmpeg"
$Ff = Join-Path $Dst "ffmpeg.exe"
$Probe = Join-Path $Dst "ffprobe.exe"
if (-not $Force -and (Test-Path $Ff) -and (Test-Path $Probe)) {
    $sizeMb = [math]::Round(((Get-Item $Ff).Length + (Get-Item $Probe).Length) / 1MB, 1)
    Write-Host "==> Bundled ffmpeg already present ($sizeMb MB): $Dst"
    return
}

$CacheDir = Join-Path $PSScriptRoot "tools\ffmpeg-essentials"
New-Item -ItemType Directory -Force -Path $CacheDir | Out-Null
$ZipPath = Join-Path $CacheDir "ffmpeg-9.0-essentials_build.zip"
# Gyan 9.0 essentials (static): ffmpeg + ffprobe + ffplay in bin/
$Url = "https://github.com/GyanD/codexffmpeg/releases/download/9.0/ffmpeg-9.0-essentials_build.zip"

if ($Force -or -not (Test-Path $ZipPath) -or ((Get-Item $ZipPath).Length -lt 1MB)) {
    Write-Host "==> Downloading FFmpeg essentials: $Url"
    $curl = Get-Command curl.exe -ErrorAction SilentlyContinue
    if ($curl) {
        & curl.exe -L --fail --retry 3 --retry-all-errors -o $ZipPath $Url
        if ($LASTEXITCODE -ne 0) { throw "curl failed ($LASTEXITCODE) downloading $Url" }
    } else {
        Invoke-WebRequest -Uri $Url -OutFile $ZipPath -UseBasicParsing
    }
}

$ExtractRoot = Join-Path $CacheDir "extract"
if (Test-Path $ExtractRoot) {
    Remove-Item -Recurse -Force $ExtractRoot
}
New-Item -ItemType Directory -Force -Path $ExtractRoot | Out-Null
Write-Host "==> Extracting $ZipPath ..."
Expand-Archive -LiteralPath $ZipPath -DestinationPath $ExtractRoot -Force

$ffmpegSrc = Get-ChildItem -Path $ExtractRoot -Recurse -Filter "ffmpeg.exe" -File | Select-Object -First 1
$ffprobeSrc = Get-ChildItem -Path $ExtractRoot -Recurse -Filter "ffprobe.exe" -File | Select-Object -First 1
if (-not $ffmpegSrc -or -not $ffprobeSrc) {
    throw "essentials zip missing ffmpeg.exe or ffprobe.exe"
}

New-Item -ItemType Directory -Force -Path $Dst | Out-Null
Copy-Item -LiteralPath $ffmpegSrc.FullName -Destination $Ff -Force
Copy-Item -LiteralPath $ffprobeSrc.FullName -Destination $Probe -Force
Remove-Item -Recurse -Force $ExtractRoot

$sizeMb = [math]::Round(((Get-Item $Ff).Length + (Get-Item $Probe).Length) / 1MB, 1)
Write-Host "==> Staged ffmpeg+ffprobe ($sizeMb MB) -> $Dst"
