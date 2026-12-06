$ErrorActionPreference = 'Stop'
$frontend = (Resolve-Path (Join-Path $PSScriptRoot '..\frontend')).Path
$src = Join-Path $frontend 'src'
$original = Join-Path $src 'App.jsx'
$sourceDir = Join-Path $PSScriptRoot '..\feature-guide-files'
if (-not (Test-Path $original)) { throw 'App.jsx is missing.' }
if (-not (Test-Path (Join-Path $sourceDir 'FeatureGuide.jsx'))) { throw 'Extract the whole ZIP into the ORBITGUARD root folder first.' }
$app = [IO.File]::ReadAllText($original)
$importAnchor = 'import OrbitViewer from "./OrbitViewer";'
$mountAnchor = '          <div className="access-panel">'
if ($app -notlike '*import FeatureGuide from*') {
  if (-not $app.Contains($importAnchor) -or -not $app.Contains($mountAnchor)) { throw 'Frontend structure differs from the reviewed version. No files changed.' }
}
$stamp = Get-Date -Format 'yyyyMMdd_HHmmss'
$backup = Join-Path $frontend ".orbitguard-backups\feature-guide_$stamp"
New-Item -ItemType Directory -Force -Path $backup | Out-Null
Copy-Item $original (Join-Path $backup 'App.jsx')
foreach ($f in @('FeatureGuide.jsx','FeatureGuide.css')) { $dest=Join-Path $src $f; if (Test-Path $dest) { Copy-Item $dest (Join-Path $backup $f) } }
try {
  Copy-Item (Join-Path $sourceDir 'FeatureGuide.jsx') (Join-Path $src 'FeatureGuide.jsx') -Force
  Copy-Item (Join-Path $sourceDir 'FeatureGuide.css') (Join-Path $src 'FeatureGuide.css') -Force
  if ($app -notlike '*import FeatureGuide from*') {
    $app = $app.Replace($importAnchor, $importAnchor + "`r`n" + 'import FeatureGuide from "./FeatureGuide";')
    $app = $app.Replace($mountAnchor, '          <FeatureGuide />' + "`r`n" + $mountAnchor)
    [IO.File]::WriteAllText($original, $app)
  }
  Write-Host 'Building frontend...' -ForegroundColor Cyan
  Push-Location $frontend
  try { & npm.cmd run build; if ($LASTEXITCODE -ne 0) { throw "Build failed: $LASTEXITCODE" } } finally { Pop-Location }
  Write-Host "PASS: Feature explanations installed. Backup: $backup" -ForegroundColor Green
} catch {
  Copy-Item (Join-Path $backup 'App.jsx') $original -Force
  foreach ($f in @('FeatureGuide.jsx','FeatureGuide.css')) {
    $dest=Join-Path $src $f; $prior=Join-Path $backup $f
    if (Test-Path $prior) { Copy-Item $prior $dest -Force } else { Remove-Item $dest -Force -ErrorAction SilentlyContinue }
  }
  throw "Installation rolled back: $_"
}
