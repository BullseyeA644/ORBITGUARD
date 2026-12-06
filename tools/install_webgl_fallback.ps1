$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$frontend = Join-Path $root 'frontend'
$src = Join-Path $frontend 'src'
$payload = Join-Path $PSScriptRoot 'webgl_fallback_files\src'
$manifest = Get-Content (Join-Path $PSScriptRoot 'webgl_fallback_files\manifest.json') -Raw | ConvertFrom-Json
$target = Join-Path $src 'OrbitViewer.jsx'
$actual = (Get-FileHash -Algorithm SHA256 $target).Hash.ToLowerInvariant()
if ($actual -ne $manifest.original_orbitviewer_sha256 -and $actual -ne $manifest.patched_orbitviewer_sha256) {
    throw 'OrbitViewer.jsx differs from the reviewed frontend. No files changed. Please send your current src/OrbitViewer.jsx.'
}
$backup = Join-Path $frontend ('.orbitguard-backups\webgl-fallback-' + (Get-Date -Format 'yyyyMMdd_HHmmss'))
New-Item -ItemType Directory -Path $backup -Force | Out-Null
Copy-Item -LiteralPath $target -Destination (Join-Path $backup 'OrbitViewer.jsx') -Force
$extra = @('webglSupport.mjs', 'webglSupport.test.mjs')
foreach ($name in $extra) {
    $existing = Join-Path $src $name
    if (Test-Path $existing) { Copy-Item -LiteralPath $existing -Destination (Join-Path $backup $name) -Force }
}
try {
    Copy-Item -LiteralPath (Join-Path $payload 'OrbitViewer.jsx') -Destination $target -Force
    foreach ($name in $extra) {
        Copy-Item -LiteralPath (Join-Path $payload $name) -Destination (Join-Path $src $name) -Force
    }
    Push-Location $frontend
    try {
        & node --test src/webglSupport.test.mjs
        if ($LASTEXITCODE -ne 0) { throw 'WebGL fallback tests failed.' }
        & npm run build
        if ($LASTEXITCODE -ne 0) { throw 'Vite build failed.' }
    }
    finally { Pop-Location }
    Write-Host "PASS: WebGL-safe fallback installed. Backup: $backup" -ForegroundColor Green
    Write-Host 'Restart Vite and hard-refresh the dashboard.'
}
catch {
    Copy-Item -LiteralPath (Join-Path $backup 'OrbitViewer.jsx') -Destination $target -Force
    foreach ($name in $extra) {
        $existing = Join-Path $backup $name
        $destination = Join-Path $src $name
        if (Test-Path $existing) { Copy-Item -LiteralPath $existing -Destination $destination -Force }
        elseif (Test-Path $destination) { Remove-Item -LiteralPath $destination -Force }
    }
    throw "WebGL fallback installation failed. Original viewer restored. $($_.Exception.Message)"
}
