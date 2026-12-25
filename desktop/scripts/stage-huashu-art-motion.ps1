# Stage huashu-art-motion render scripts into bundle-resources/third_party (desktop insert_motion).
param(
    [Parameter(Mandatory = $true)]
    [string]$BundleRoot,
    [switch]$Force
)

$ErrorActionPreference = "Stop"
$BundleRoot = (Resolve-Path $BundleRoot).Path
$Dest = Join-Path $BundleRoot "third_party\huashu-art-motion"
$RenderPy = Join-Path $Dest "scripts\engine\render.py"
$Vendor = Join-Path $PSScriptRoot "tools\huashu-art-motion"
$VendorRender = Join-Path $Vendor "scripts\engine\render.py"

function Copy-HuashuTree([string]$From, [string]$To) {
    if (Test-Path $To) { Remove-Item -LiteralPath $To -Recurse -Force }
    New-Item -ItemType Directory -Force -Path (Split-Path $To -Parent) | Out-Null
    $null = & robocopy $From $To /E /NFL /NDL /NJH /NJS
    if ($LASTEXITCODE -ge 8) {
        throw "robocopy huashu failed (exit $LASTEXITCODE)"
    }
    $global:LASTEXITCODE = 0
}

function Stage-HuashuScriptsFromPath([string]$ScriptsRoot) {
    if (-not (Test-Path (Join-Path $ScriptsRoot "engine\render.py"))) {
        throw "Huashu scripts missing engine/render.py under: $ScriptsRoot"
    }
    if (Test-Path $Dest) {
        Remove-Item -LiteralPath $Dest -Recurse -Force
    }
    New-Item -ItemType Directory -Force -Path $Dest | Out-Null
    Copy-HuashuTree $ScriptsRoot (Join-Path $Dest "scripts")
    if (-not (Test-Path $RenderPy)) {
        throw "Stage failed: $RenderPy"
    }
}

function Remove-HuashuGitMetadata {
    $metadataPaths = @(
        (Join-Path $Dest ".git"),
        (Join-Path (Split-Path $BundleRoot -Parent) "target\release\bundle-resources\third_party\huashu-art-motion\.git")
    )
    foreach ($metadataPath in $metadataPaths) {
        if (Test-Path -LiteralPath $metadataPath) {
            Remove-Item -LiteralPath $metadataPath -Recurse -Force
        }
    }
}

function Stage-HuashuFromGitZip {
    $ZipUrls = @(
        "https://ghfast.top/https://github.com/alchaincyf/huashu-art-motion/archive/refs/heads/main.zip",
        "https://codeload.github.com/alchaincyf/huashu-art-motion/zip/refs/heads/main",
        "https://github.com/alchaincyf/huashu-art-motion/archive/refs/heads/main.zip"
    )
    $tmpRoot = Join-Path $env:TEMP ("ainews-huashu-stage-" + [guid]::NewGuid().ToString("n"))
    $zipPath = Join-Path $tmpRoot "repo.zip"
    New-Item -ItemType Directory -Force -Path $tmpRoot | Out-Null
    $downloaded = $false
    foreach ($url in $ZipUrls) {
        Write-Host "==> Downloading huashu-art-motion zip from $url"
        if (Test-Path $zipPath) { Remove-Item -LiteralPath $zipPath -Force }
        $curl = Start-Process -FilePath "curl.exe" -ArgumentList @(
            "-fSL", "--connect-timeout", "30", "--max-time", "1800",
            "-o", $zipPath, $url
        ) -Wait -PassThru -NoNewWindow
        if ($curl.ExitCode -eq 0 -and (Test-Path $zipPath) -and ((Get-Item $zipPath).Length -gt 1MB)) {
            $downloaded = $true
            break
        }
        Write-Host "==> Zip download failed (curl exit $($curl.ExitCode))"
    }
    if (-not $downloaded) {
        throw "Failed to download huashu-art-motion source zip"
    }
    $extract = Join-Path $tmpRoot "extract"
    Expand-Archive -LiteralPath $zipPath -DestinationPath $extract -Force
    $repoDir = Get-ChildItem -Path $extract -Directory | Select-Object -First 1
    if (-not $repoDir) {
        throw "Zip extract produced no repo directory"
    }
    $scriptsRoot = Join-Path $repoDir.FullName "scripts"
    Stage-HuashuScriptsFromPath $scriptsRoot
    Remove-Item -LiteralPath $tmpRoot -Recurse -Force -ErrorAction SilentlyContinue
}

function Stage-HuashuFromGitSparse {
    $parent = Split-Path $Dest -Parent
    New-Item -ItemType Directory -Force -Path $parent | Out-Null

    $Repo = "https://github.com/alchaincyf/huashu-art-motion.git"
    $Mirrors = @(
        $Repo,
        "https://ghfast.top/$Repo",
        "https://mirror.ghproxy.com/$Repo"
    )

    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    foreach ($url in $Mirrors) {
        Write-Host "==> Cloning huashu-art-motion (sparse scripts) from $url"
        if (Test-Path $Dest) { Remove-Item -LiteralPath $Dest -Recurse -Force }
        $clone = Start-Process -FilePath "git.exe" -ArgumentList @(
            "-c", "http.lowSpeedLimit=1000",
            "-c", "http.lowSpeedTime=60",
            "clone", "--depth", "1", "--filter=blob:none", "--sparse",
            $url, $Dest
        ) -Wait -PassThru -NoNewWindow
        if ($clone.ExitCode -ne 0) { continue }
        $sparse = Start-Process -FilePath "git.exe" -ArgumentList @(
            "-C", $Dest, "sparse-checkout", "set", "--cone", "scripts"
        ) -Wait -PassThru -NoNewWindow
        if ($sparse.ExitCode -ne 0) { continue }
        if (Test-Path $RenderPy) { return }
    }
    $ErrorActionPreference = $prevEap
    throw "git sparse clone did not produce $RenderPy"
}

if (-not $Force -and (Test-Path $RenderPy)) {
    Remove-HuashuGitMetadata
    Write-Host "==> Huashu motion engine already staged: $RenderPy"
    return
}

if ($Force -and (Test-Path $Dest)) {
    Remove-Item -LiteralPath $Dest -Recurse -Force
}

if (Test-Path $VendorRender) {
    Write-Host "==> Staging Huashu from vendored cache: $Vendor"
    Copy-HuashuTree $Vendor $Dest
    Remove-HuashuGitMetadata
    if (-not (Test-Path $RenderPy)) { throw "Vendored cache missing $RenderPy" }
    Write-Host "==> Huashu motion engine staged from vendor"
    return
}

$staged = $false
try {
    Stage-HuashuFromGitZip
    $staged = $true
    Write-Host "==> Huashu motion engine staged from source zip"
} catch {
    Write-Host "==> Zip stage failed ($($_.Exception.Message)); trying git sparse clone..."
}

if (-not $staged) {
    try {
        Stage-HuashuFromGitSparse
        $staged = $true
        Write-Host "==> Huashu motion engine staged from git sparse checkout"
    } catch {
        throw "Failed to stage huashu-art-motion (zip and git). Expected: $RenderPy"
    }
}

Remove-HuashuGitMetadata

$scriptCount = (Get-ChildItem -Path (Join-Path $Dest "scripts") -Recurse -File -ErrorAction SilentlyContinue | Measure-Object).Count
Write-Host "==> Huashu motion engine ready ($scriptCount files under scripts/): $Dest"

if (-not (Test-Path $VendorRender)) {
    Write-Host "==> Updating vendored cache at $Vendor (for offline builds)"
    Copy-HuashuTree $Dest $Vendor
}
