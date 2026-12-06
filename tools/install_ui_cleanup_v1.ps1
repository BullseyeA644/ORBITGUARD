$ErrorActionPreference = 'Stop'
$project = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$frontend = Join-Path $project 'frontend'
$src = Join-Path $frontend 'src'
$panelPath = Join-Path $src 'GpTemporalPanel.jsx'
$cssPath = Join-Path $src 'GpTemporalPanel.css'
if (-not (Test-Path $panelPath) -or -not (Test-Path $cssPath)) { throw 'Missing GP temporal frontend files.' }
$panel = [IO.File]::ReadAllText($panelPath)
$css = [IO.File]::ReadAllText($cssPath)
$old = '<button className="ogtm-secondary" type="button" onClick={() => run(''benchmark'')} disabled={!apiKey || !!pending}>{pending === ''benchmark'' ? ''Testing…'' : ''Controlled ML vs rules experiment''}</button>'
if (-not $panel.Contains($old) -and -not $panel.Contains('ogtm-legacy-benchmark')) {
  throw 'GP temporal component differs from the reviewed version. No changes made.'
}
$backup = Join-Path $frontend ('.orbitguard-backups\ui-cleanup-v1_' + (Get-Date -Format 'yyyyMMdd_HHmmss'))
New-Item -Path $backup -ItemType Directory -Force | Out-Null
Copy-Item $panelPath (Join-Path $backup 'GpTemporalPanel.jsx') -Force
Copy-Item $cssPath (Join-Path $backup 'GpTemporalPanel.css') -Force
try {
  if ($panel.Contains($old)) {
    $new = @'
<details className="ogtm-legacy-benchmark">
        <summary>Older two-method experiment (optional)</summary>
        <p>For the latest comparison of rules, Isolation Forest, and LOF, use the three-method research panel below.</p>
        <button className="ogtm-secondary" type="button" onClick={() => run('benchmark')} disabled={!apiKey || !!pending}>{pending === 'benchmark' ? 'Testing…' : 'Run older two-method benchmark'}</button>
      </details>
'@
    $panel = $panel.Replace($old, $new.Trim())
    [IO.File]::WriteAllText($panelPath, $panel)
  }
  if (-not $css.Contains('.ogtm-legacy-benchmark')) {
    $css += @'

/* November demo: secondary benchmark stays available, collapsed by default. */
.ogtm-legacy-benchmark { width:100%; border:1px solid rgba(149,181,205,.25); border-radius:9px; padding:10px 12px; }
.ogtm-legacy-benchmark summary { cursor:pointer; font-weight:600; }
.ogtm-legacy-benchmark p { font-size:.88rem; line-height:1.5; margin:10px 0; opacity:.85; }
.ogtm-legacy-benchmark button { margin-top:4px; }
'@
    [IO.File]::WriteAllText($cssPath, $css)
  }
  Push-Location $frontend
  try {
    & npm.cmd run build
    if ($LASTEXITCODE -ne 0) { throw "Frontend build failed: $LASTEXITCODE" }
  } finally { Pop-Location }
  Write-Host "PASS: Old two-method experiment collapsed by default. Current three-method LOF panel stays unchanged." -ForegroundColor Green
  Write-Host "Backup: $backup"
} catch {
  Copy-Item (Join-Path $backup 'GpTemporalPanel.jsx') $panelPath -Force
  Copy-Item (Join-Path $backup 'GpTemporalPanel.css') $cssPath -Force
  throw "Update rolled back: $($_.Exception.Message)"
}
