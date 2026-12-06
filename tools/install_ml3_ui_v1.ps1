$ErrorActionPreference = 'Stop'
$project = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$frontend = Join-Path $project 'frontend'
$src = Join-Path $frontend 'src'
$appPath = Join-Path $src 'App.jsx'
$package = Join-Path $project 'ml3-ui-files'
if (-not (Test-Path $appPath)) { throw 'Missing frontend/src/App.jsx' }
foreach ($file in @('MlThreeMethodPanel.jsx','MlThreeMethodPanel.css')) {
  if (-not (Test-Path (Join-Path $package $file))) { throw "Missing packaged file $file. Extract ZIP into the ORBITGUARD root folder." }
}
$app = [IO.File]::ReadAllText($appPath)
$importAnchor = "import GpTemporalPanel from './GpTemporalPanel';"
$mountAnchor = '<GpTemporalPanel apiKey={activeKeys[selected]} />'
if ($app -notmatch 'import\s+MlThreeMethodPanel\s+from') {
  if (-not $app.Contains($importAnchor) -or -not $app.Contains($mountAnchor)) {throw 'App.jsx differs from reviewed version; no files changed. Send current App.jsx for adaptation.'}
}
$stamp = Get-Date -Format 'yyyyMMdd_HHmmss'
$backup = Join-Path $frontend ".orbitguard-backups\ml3-ui_$stamp"
New-Item -Path $backup -ItemType Directory -Force | Out-Null
Copy-Item $appPath (Join-Path $backup 'App.jsx') -Force
foreach ($file in @('MlThreeMethodPanel.jsx','MlThreeMethodPanel.css')) {
  $target = Join-Path $src $file
  if (Test-Path $target) { Copy-Item $target (Join-Path $backup $file) -Force }
}
try {
  foreach ($file in @('MlThreeMethodPanel.jsx','MlThreeMethodPanel.css')) {
    Copy-Item (Join-Path $package $file) (Join-Path $src $file) -Force
  }
  if ($app -notmatch 'import\s+MlThreeMethodPanel\s+from') {
    $app = $app.Replace($importAnchor, $importAnchor + "`r`n" + "import MlThreeMethodPanel from './MlThreeMethodPanel';")
    $app = $app.Replace($mountAnchor, $mountAnchor + "`r`n              <MlThreeMethodPanel apiKey={activeKeys[selected]} />")
    [IO.File]::WriteAllText($appPath, $app)
  }
  Push-Location $frontend
  try { & npm.cmd run build; if ($LASTEXITCODE -ne 0) { throw "Build failed ($LASTEXITCODE)" } }
  finally { Pop-Location }
  Write-Host "PASS: three-method AI/ML UI installed. Backup: $backup" -ForegroundColor Green
} catch {
  Copy-Item (Join-Path $backup 'App.jsx') $appPath -Force
  foreach ($file in @('MlThreeMethodPanel.jsx','MlThreeMethodPanel.css')) {
    $old=Join-Path $backup $file; $target=Join-Path $src $file
    if (Test-Path $old) { Copy-Item $old $target -Force } else { Remove-Item $target -Force -ErrorAction SilentlyContinue }
  }
  throw "Installation rolled back: $($_.Exception.Message)"
}
