# OrbitGuard November 19 demo UI patch. Frontend-only. No API keys or backend changes.
$ErrorActionPreference = 'Stop'
$projectRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$frontend = Join-Path $projectRoot 'frontend'
$srcRoot = Join-Path $PSScriptRoot 'demo_ui_v1_files'
$manifestPath = Join-Path $srcRoot 'manifest.json'
$manifest = Get-Content -LiteralPath $manifestPath -Raw | ConvertFrom-Json
if (-not (Test-Path (Join-Path $frontend 'src\App.jsx'))) {
    throw "Frontend not found at $frontend. Extract ZIP into the ORBITGUARD root folder (beside frontend and backend)."
}
function Get-HashLower([string]$path) {
    if (-not (Test-Path -LiteralPath $path)) { return $null }
    return (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash.ToLowerInvariant()
}
$allInstalled = $true
foreach ($entry in $manifest.files) {
    $rel = $entry.path.Replace('/', '\')
    $target = Join-Path $frontend $rel
    $payload = Join-Path $srcRoot $rel
    if (-not (Test-Path -LiteralPath $payload)) { throw "Missing patch payload: $rel" }
    if ((Get-HashLower $payload) -ne $entry.sha256_after) { throw "Patch integrity check failed: $rel" }
    $current = Get-HashLower $target
    if ($current -eq $entry.sha256_after) { continue }
    $allInstalled = $false
    if ($null -eq $entry.sha256_before) {
        if ($null -ne $current) { throw "Unexpected existing file $rel. No files changed. Please share this file for review." }
    } elseif ($current -ne $entry.sha256_before) {
        throw "Your $rel changed after the uploaded review. No files changed. Please send the updated frontend source before installing."
    }
}
if ($allInstalled) { Write-Host 'OrbitGuard demo UI patch is already installed.' -ForegroundColor Green; exit 0 }
$stamp = Get-Date -Format 'yyyyMMdd_HHmmss'
$backupRoot = Join-Path $frontend ('.orbitguard-backups\demo-ui-v1_' + $stamp)
New-Item -ItemType Directory -Path $backupRoot -Force | Out-Null
$wasPresent = @{}
try {
    foreach ($entry in $manifest.files) {
        $rel = $entry.path.Replace('/', '\')
        $target = Join-Path $frontend $rel
        $backup = Join-Path $backupRoot $rel
        $exists = Test-Path -LiteralPath $target
        $wasPresent[$rel] = $exists
        if ($exists) {
            New-Item -ItemType Directory -Path (Split-Path -Parent $backup) -Force | Out-Null
            Copy-Item -LiteralPath $target -Destination $backup -Force
        }
    }
    foreach ($entry in $manifest.files) {
        $rel = $entry.path.Replace('/', '\')
        $target = Join-Path $frontend $rel
        $payload = Join-Path $srcRoot $rel
        New-Item -ItemType Directory -Path (Split-Path -Parent $target) -Force | Out-Null
        Copy-Item -LiteralPath $payload -Destination $target -Force
    }
    Write-Host 'Building frontend to verify the patch...' -ForegroundColor Cyan
    Push-Location $frontend
    try {
        & npm.cmd run build
        if ($LASTEXITCODE -ne 0) { throw "npm run build failed (exit $LASTEXITCODE)." }
    } finally { Pop-Location }
    Write-Host "PASS. Demo UI installed. Backup: $backupRoot" -ForegroundColor Green
    Write-Host 'Open or refresh http://127.0.0.1:5173/'
} catch {
    Write-Warning "Install/build failed: $($_.Exception.Message). Restoring original frontend files."
    foreach ($entry in $manifest.files) {
        $rel = $entry.path.Replace('/', '\')
        $target = Join-Path $frontend $rel
        if ($wasPresent.ContainsKey($rel) -and $wasPresent[$rel]) {
            $backup = Join-Path $backupRoot $rel
            if (Test-Path -LiteralPath $backup) { Copy-Item -LiteralPath $backup -Destination $target -Force }
        } elseif ($wasPresent.ContainsKey($rel) -and (Test-Path -LiteralPath $target)) {
            Remove-Item -LiteralPath $target -Force
        }
    }
    throw
}
