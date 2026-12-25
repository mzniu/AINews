# Install ainews-premium DSH profile (file: plugin bundle).
$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
$PluginDir = Join-Path $RepoRoot "desktop\dsh-plugins\ainews-premium"
if (-not (Test-Path $PluginDir)) {
    throw "Plugin directory not found: $PluginDir"
}

$dsh = Get-Command dsh -ErrorAction SilentlyContinue
if (-not $dsh) {
    Write-Warning "dsh CLI not on PATH. Install deepseek-harness-sdk and ensure Scripts is on PATH."
    exit 1
}

$dist = Join-Path $PluginDir "dist"
if (-not (Test-Path $dist)) {
    Write-Host "dist/ missing — run: cd $PluginDir && pnpm install && pnpm run build"
}

$profile = "ainews-premium"
Write-Host "Adding plugin to profile $profile from $PluginDir"
& dsh plugin --profile $profile add "file:$PluginDir"
Write-Host "Done. Set PREMIUM_DSH_PROFILE=ainews-premium and restart AINews."
