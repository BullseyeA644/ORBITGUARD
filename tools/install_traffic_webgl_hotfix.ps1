# ORBITGUARD: isolate TrafficOverview WebGL failures. Frontend only.
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$frontend = Join-Path $root 'frontend'
$source = Join-Path $frontend 'src'
$target = Join-Path $source 'TrafficOverview.jsx'
$payload = Join-Path $PSScriptRoot 'traffic_webgl_hotfix_files\TrafficOverview.jsx'
$manifest = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'traffic_webgl_hotfix_files\manifest.json') -Raw | ConvertFrom-Json
$webgl = Join-Path $source 'webglSupport.mjs'
if (-not (Test-Path -LiteralPath $webgl)) { throw 'Missing src/webglSupport.mjs. Install the previous WebGL-safe viewer patch first.' }
if (-not (Test-Path -LiteralPath $target)) { throw "Missing $target. Extract this ZIP to the ORBITGUARD root directory." }
$actual = (Get-FileHash -LiteralPath $target -Algorithm SHA256).Hash.ToLowerInvariant()
if ($actual -eq $manifest.after_sha256) {
    Write-Host 'PASS: Traffic Overview WebGL guard already installed.' -ForegroundColor Green
    exit 0
}
if ($actual -ne $manifest.before_sha256) {
    throw 'TrafficOverview.jsx differs from the uploaded frontend. No changes made. Send your current TrafficOverview.jsx for a safe patch.'
}
$backupDir = Join-Path $frontend ('.orbitguard-backups\traffic-webgl-' + (Get-Date -Format 'yyyyMMdd_HHmmss'))
New-Item -ItemType Directory -Path $backupDir -Force | Out-Null
Copy-Item -LiteralPath $target -Destination (Join-Path $backupDir 'TrafficOverview.jsx') -Force
try {
    Copy-Item -LiteralPath $payload -Destination $target -Force
    $installed = (Get-FileHash -LiteralPath $target -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($installed -ne $manifest.after_sha256) { throw 'Installed file checksum mismatch.' }
    Push-Location $frontend
    try {
        & node --test src/webglSupport.test.mjs
        if ($LASTEXITCODE -ne 0) { throw 'WebGL capability checks failed.' }
        & npm.cmd run build
        if ($LASTEXITCODE -ne 0) { throw 'Frontend build failed.' }
    }
    finally { Pop-Location }
    Write-Host "PASS: Traffic Overview guarded. Backup: $backupDir" -ForegroundColor Green
    Write-Host 'Restart Vite (npm run dev -- --force) and hard-refresh the dashboard.'
}
catch {
    Copy-Item -LiteralPath (Join-Path $backupDir 'TrafficOverview.jsx') -Destination $target -Force
    throw "Patch verification failed, original TrafficOverview.jsx restored. $($_.Exception.Message)"
}
