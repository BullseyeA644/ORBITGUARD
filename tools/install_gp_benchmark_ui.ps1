$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$frontend = Join-Path $root 'frontend'
$upgrade = Join-Path $root 'upgrades\gp_benchmark_ui'
$panel = Join-Path $frontend 'src\GpTemporalPanel.jsx'
$css = Join-Path $frontend 'src\GpTemporalPanel.css'
$client = Join-Path $frontend 'src\gpTemporalClient.mjs'
$backupPanel = "$panel.beforeBenchmarkUI"
$backupCss = "$css.beforeBenchmarkUI"
$helper = Join-Path $frontend 'src\gpBenchmarkPresentation.mjs'
$test = Join-Path $frontend 'tests\gpBenchmarkPresentation.test.mjs'

foreach ($f in @($panel, $css, $client,
   (Join-Path $upgrade 'src\GpTemporalPanel.jsx'),
   (Join-Path $upgrade 'src\GpTemporalPanel.css'),
   (Join-Path $upgrade 'src\gpBenchmarkPresentation.mjs'),
   (Join-Path $upgrade 'tests\gpBenchmarkPresentation.test.mjs'))) {
    if (!(Test-Path -LiteralPath $f)) { throw "Missing required file: $f" }
}
$current = Get-Content -LiteralPath $panel -Raw
if (!$current.Contains('Controlled feature perturbation') -or !$current.Contains('gpTemporalClient.mjs')) {
    throw 'Unexpected GpTemporalPanel.jsx layout. Nothing changed.'
}
$hadHelper = Test-Path -LiteralPath $helper
$hadTest = Test-Path -LiteralPath $test
if ($hadHelper -or $hadTest) {
    throw 'Presentation helper or test already exists. Nothing changed. This patch is intended for one installation.'
}
Copy-Item -LiteralPath $panel -Destination $backupPanel -Force
Copy-Item -LiteralPath $css -Destination $backupCss -Force
try {
    Copy-Item -LiteralPath (Join-Path $upgrade 'src\GpTemporalPanel.jsx') -Destination $panel -Force
    Copy-Item -LiteralPath (Join-Path $upgrade 'src\GpTemporalPanel.css') -Destination $css -Force
    Copy-Item -LiteralPath (Join-Path $upgrade 'src\gpBenchmarkPresentation.mjs') -Destination $helper
    Copy-Item -LiteralPath (Join-Path $upgrade 'tests\gpBenchmarkPresentation.test.mjs') -Destination $test
    Push-Location $frontend
    try {
        & node --test tests/gpTemporalClient.test.mjs tests/gpBenchmarkPresentation.test.mjs
        if ($LASTEXITCODE -ne 0) { throw 'Frontend tests failed.' }
        if (Test-Path -LiteralPath (Join-Path $frontend 'node_modules')) {
            & npm.cmd run build
            if ($LASTEXITCODE -ne 0) { throw 'Frontend build failed.' }
        } else {
            Write-Host 'Build skipped because node_modules is not present.'
        }
    } finally { Pop-Location }
    Write-Host 'SUCCESS: Benchmark UI updated. Refresh http://localhost:5173.'
    Write-Host 'Only the GP temporal panel, its CSS, and new presentation helper/test were changed.'
} catch {
    Copy-Item -LiteralPath $backupPanel -Destination $panel -Force
    Copy-Item -LiteralPath $backupCss -Destination $css -Force
    if (!$hadHelper) { Remove-Item -LiteralPath $helper -ErrorAction SilentlyContinue }
    if (!$hadTest) { Remove-Item -LiteralPath $test -ErrorAction SilentlyContinue }
    Write-Host 'Installation failed. Original UI files restored.'
    throw
}
