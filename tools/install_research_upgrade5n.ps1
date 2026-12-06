# OrbitGuard one-command research upgrade 5N.
# Verifies compatibility before modifying user files. Preserves backups.
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$backend = Join-Path $root 'backend'
$frontend = Join-Path $root 'frontend'
$python = Join-Path $backend 'venv\Scripts\python.exe'

if (-not (Test-Path $python)) { throw 'Backend Python virtual environment not found.' }
$apiTarget = Join-Path $backend 'app\api\cdm_research.py'
$panelTarget = Join-Path $frontend 'src\ResearchCdmPanel.jsx'
$adapterTarget = Join-Path $backend 'app\services\cdm_itrf_adapter.py'
$tailTarget = Join-Path $backend 'app\services\cdm_tail_diagnostic.py'
$clientTarget = Join-Path $frontend 'src\researchCdmClient.mjs'
$presentationTarget = Join-Path $frontend 'src\researchCdmPresentation.mjs'
foreach ($path in @($apiTarget, $panelTarget, $adapterTarget, $tailTarget, $clientTarget, $presentationTarget)) {
    if (-not (Test-Path $path)) { throw "Missing required existing file: $path" }
}
$api = Get-Content $apiTarget -Raw
$panel = Get-Content $panelTarget -Raw
if (-not $api.Contains('evaluate_cdm_pc_with_tail_diagnostic')) {
    throw 'Expected 5L tail API missing. Refusing to overwrite a different version.'
}
if (-not $panel.Contains('Load extreme-tail example') -or -not $panel.Contains('presentResearchPc')) {
    throw 'Expected 5M React panel missing. Refusing to overwrite a different version.'
}
$stamp = Get-Date -Format 'yyyyMMdd_HHmmss'
$copies = @(
    @('backend\app\api\cdm_research.py', 'backend\app\api\cdm_research.py'),
    @('frontend\src\ResearchCdmPanel.jsx', 'frontend\src\ResearchCdmPanel.jsx'),
    @('frontend\src\researchCdmSensitivity.mjs', 'frontend\src\researchCdmSensitivity.mjs'),
    @('frontend\tests\researchCdmUpgrade5n.test.mjs', 'frontend\tests\researchCdmUpgrade5n.test.mjs'),
    @('backend\tests\test_cdm_frame_api5n.py', 'backend\tests\test_cdm_frame_api5n.py'),
    @('backend\check_cdm_reference_pipeline5n.py', 'backend\check_cdm_reference_pipeline5n.py')
)
$rollback = @()
try {
    foreach ($item in $copies) {
        $source = Join-Path $PSScriptRoot ('payload5n\' + $item[0])
        $target = Join-Path $root $item[1]
        if (-not (Test-Path $source)) { throw "Missing ZIP payload file: $source" }
        $existed = Test-Path $target
        $backup = if ($existed) { "$target.before5n.$stamp" } else { $null }
        if ($existed) { Copy-Item $target $backup -ErrorAction Stop }
        $rollback += @{ Target=$target; Backup=$backup; Existed=$existed }
        Copy-Item $source $target -Force -ErrorAction Stop
    }
    Write-Host 'Installed research upgrade 5N. Starting backend CDM regression tests...' -ForegroundColor Cyan
    Push-Location $backend
    try { & $python -m unittest discover -s tests -p 'test_cdm*.py' }
    finally { Pop-Location }
    if ($LASTEXITCODE -ne 0) { throw 'Backend CDM regression failed.' }
    Write-Host 'Starting frontend regression tests...' -ForegroundColor Cyan
    Push-Location $frontend
    try { & node --test tests/researchCdmClient.test.mjs tests/researchCdmTailClient.test.mjs tests/researchCdmUpgrade5n.test.mjs }
    finally { Pop-Location }
    if ($LASTEXITCODE -ne 0) { throw 'Frontend regression failed.' }
    Write-Host 'Research upgrade installed and checks passed.' -ForegroundColor Green
    Write-Host 'Backups have suffix .before5n.' -ForegroundColor Green
    Write-Host 'Restart backend if not running with --reload, then refresh localhost:5173.' -ForegroundColor Cyan
}
catch {
    Write-Host "Install or tests failed: $_" -ForegroundColor Red
    for ($i = $rollback.Count - 1; $i -ge 0; $i--) {
        $item = $rollback[$i]
        if ($item.Existed -and $item.Backup) { Copy-Item $item.Backup $item.Target -Force }
        elseif (Test-Path $item.Target) { Remove-Item $item.Target -Force }
    }
    Write-Host 'Original tracked files restored where possible.' -ForegroundColor Yellow
    throw
}
