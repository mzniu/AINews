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

function Test-BundledFfprobeReady([string]$Dir) {
    $probePath = Join-Path $Dir "ffprobe.exe"
    if (-not (Test-Path $probePath)) { return $false }
    # Gyan essentials ffprobe is a large static binary. The Remotion compositor
    # ffprobe is ~170 KB and will not start without avcodec-61.dll beside it.
    if ((Get-Item $probePath).Length -ge 5MB) { return $true }
    return Test-Path (Join-Path $Dir "avcodec-61.dll")
}

function Copy-SharedFfprobeDlls([string]$ProbeSource, [string]$DestDir) {
    $from = Split-Path -Parent $ProbeSource
    $dlls = Get-ChildItem -Path $from -Filter "*.dll" -File -ErrorAction SilentlyContinue
    foreach ($dll in $dlls) {
        Copy-Item -LiteralPath $dll.FullName -Destination (Join-Path $DestDir $dll.Name) -Force
    }
    return (Test-Path (Join-Path $DestDir "avcodec-61.dll"))
}

if (-not $Force -and (Test-Path $Ff) -and (Test-BundledFfprobeReady $Dst)) {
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
    $mirrors = @(
        $Url,
        "https://ghfast.top/https://github.com/GyanD/codexffmpeg/releases/download/9.0/ffmpeg-9.0-essentials_build.zip",
        "https://mirror.ghproxy.com/https://github.com/GyanD/codexffmpeg/releases/download/9.0/ffmpeg-9.0-essentials_build.zip"
    )
    $downloaded = $false
    foreach ($candidate in $mirrors) {
        Write-Host "==> Downloading FFmpeg essentials: $candidate"
        if (Get-Command curl.exe -ErrorAction SilentlyContinue) {
            cmd /c "curl.exe -L --fail --retry 3 --retry-all-errors -sS -o `"$ZipPath`" `"$candidate`"" 2>$null
            if ($LASTEXITCODE -eq 0 -and (Test-Path $ZipPath) -and (Get-Item $ZipPath).Length -gt 1MB) {
                $downloaded = $true
                break
            }
        } else {
            try {
                Invoke-WebRequest -Uri $candidate -OutFile $ZipPath -UseBasicParsing
                if ((Get-Item $ZipPath).Length -gt 1MB) {
                    $downloaded = $true
                    break
                }
            } catch {
                Write-Host "    download failed: $_"
            }
        }
    }
    if (-not $downloaded) {
        $pyRoot = Join-Path $BundleRoot "python"
        $imgio = Get-ChildItem -Path (Join-Path $pyRoot "Lib\site-packages\imageio_ffmpeg\binaries") -Filter "ffmpeg-win-*.exe" -ErrorAction SilentlyContinue |
            Select-Object -First 1
        if ($imgio) {
            Write-Warning "FFmpeg zip download failed; staging ffmpeg from bundled imageio_ffmpeg."
            New-Item -ItemType Directory -Force -Path $Dst | Out-Null
            Copy-Item -LiteralPath $imgio.FullName -Destination $Ff -Force
            $probeCand = @(
                (Join-Path $BundleRoot "ffmpeg\ffprobe.exe"),
                (Join-Path $BundleRoot "app\remotion\node_modules\@remotion\compositor-win32-x64-msvc\ffprobe.exe")
            )
            $stagedProbe = $false
            foreach ($c in $probeCand) {
                if ($c -and (Test-Path $c) -and ($c -ne $Probe)) {
                    Copy-Item -LiteralPath $c -Destination $Probe -Force
                    $stagedProbe = Copy-SharedFfprobeDlls $c $Dst
                    break
                }
            }
            if (-not $stagedProbe) {
                throw @"
FFmpeg download failed and no ffprobe.exe fallback found.
  Place ffmpeg-9.0-essentials_build.zip at: $ZipPath
  Or ensure bundle-resources/ffmpeg/ffprobe.exe exists before build.
"@
            }
            $sizeMb = [math]::Round(((Get-Item $Ff).Length + (Get-Item $Probe).Length) / 1MB, 1)
            Write-Host "==> Staged ffmpeg+ffprobe ($sizeMb MB) from fallbacks -> $Dst"
            return
        }
        throw "FFmpeg download failed (GitHub 与镜像均不可用)。可手动将 ffmpeg-9.0-essentials_build.zip 放到 $ZipPath 后重试。"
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
