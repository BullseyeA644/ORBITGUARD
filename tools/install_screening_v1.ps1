$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$backend = Join-Path $root 'backend'
if (-not (Test-Path (Join-Path $backend 'app\main.py'))) { throw "ORBITGUARD backend not found: $backend. Extract ZIP at ORBITGUARD root." }
$python = Join-Path $backend 'venv\Scripts\python.exe'
if (-not (Test-Path $python)) { throw 'Python venv not found at backend\venv\Scripts\python.exe' }
$expected = @{
 'app\api\real_sgp4_screening.py' = '90e3dbaa6c0c8ee25909a2b0de78a2ad075363e3d2d9512d0d542296ace620ff'
 'app\services\real_adaptive_screening.py' = '24dc47386f6d0263ccd87b7350b2254a88e0ceb8d57b05532cb0f60694766415'
}
foreach ($rel in $expected.Keys) {
 $target = Join-Path $backend $rel
 if (-not (Test-Path $target)) { throw "Missing backend file: $rel" }
 $actual = (Get-FileHash -LiteralPath $target -Algorithm SHA256).Hash.ToLowerInvariant()
 if ($actual -ne $expected[$rel]) { throw "Source mismatch: $rel. No changes made. Upload your latest backend before applying this patch." }
}
$stamp = Get-Date -Format 'yyyyMMdd_HHmmss'
$backup = Join-Path $backend ".orbitguard-backups\screening-v1_$stamp"
$files = @('app\api\real_sgp4_screening.py','app\services\real_adaptive_screening.py','app\services\screening_review.py','tests\test_screening_review_v1.py')
$existed = @{}
foreach ($rel in $files) {
 $dest = Join-Path $backend $rel
 $existed[$rel] = Test-Path $dest
 if ($existed[$rel]) {
  $saved = Join-Path $backup $rel
  New-Item -ItemType Directory -Path (Split-Path -Parent $saved) -Force | Out-Null
  Copy-Item -LiteralPath $dest -Destination $saved -Force
 }
}
try {
 foreach ($rel in $files) {
  $src = Join-Path $root $rel
  if (-not (Test-Path $src)) { throw "Missing extracted patch file: $src" }
  $dest = Join-Path $backend $rel
  New-Item -ItemType Directory -Path (Split-Path -Parent $dest) -Force | Out-Null
  Copy-Item -LiteralPath $src -Destination $dest -Force
 }
 Push-Location $backend
 try {
  & $python -m compileall -q app\api\real_sgp4_screening.py app\services\real_adaptive_screening.py app\services\screening_review.py
  if ($LASTEXITCODE -ne 0) { throw 'Python compile check failed' }
  & $python -m pytest -q tests
  if ($LASTEXITCODE -ne 0) { throw 'Dedicated backend tests failed' }
 } finally { Pop-Location }
 Write-Host "PASS: Screening update installed. Backup: $backup" -ForegroundColor Green
 Write-Host 'Restart backend server if it is not using --reload.'
 Write-Host 'New read-only review endpoint: /api/v1/coordination/real-data/stations/screening/review?horizon_minutes=15'
 Write-Host 'Extended screening: /api/v1/coordination/real-data/stations/screening/extended?horizon_minutes=90'
} catch {
 foreach ($rel in $files) {
  $dest = Join-Path $backend $rel
  if ($existed[$rel]) { Copy-Item -LiteralPath (Join-Path $backup $rel) -Destination $dest -Force }
  elseif (Test-Path $dest) { Remove-Item -LiteralPath $dest -Force }
 }
 Write-Host 'INSTALLATION FAILED. Original backend files restored.' -ForegroundColor Red
 throw
}
