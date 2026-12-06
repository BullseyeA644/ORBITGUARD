$ErrorActionPreference = 'Stop'
$frontend = (Resolve-Path (Join-Path $PSScriptRoot '..\frontend')).Path
$src = Join-Path $frontend 'src'
$panel = Join-Path $src 'RealSgp4ScreeningPanel.jsx'
$component = Join-Path $src 'ScreeningCoveragePanel.jsx'
$css = Join-Path $src 'screeningCoverage.css'
if (-not (Test-Path $panel)) { throw 'RealSgp4ScreeningPanel.jsx missing. No changes made.' }
if (-not (Test-Path $component) -or -not (Test-Path $css)) { throw 'ScreeningCoveragePanel.jsx or screeningCoverage.css missing. Re-extract the ZIP into the ORBITGUARD root, then retry.' }
$original = [IO.File]::ReadAllText($panel)
if ($original -notmatch 'export default function RealSgp4ScreeningPanel' -or $original -notmatch 'return \(') { throw 'Unexpected screening panel structure. No changes made.' }
$backupDir = Join-Path $frontend ('.orbitguard-backups\screening-ui-fixed_' + (Get-Date -Format 'yyyyMMdd_HHmmss'))
New-Item -ItemType Directory -Force -Path $backupDir | Out-Null
Copy-Item -LiteralPath $panel -Destination (Join-Path $backupDir 'RealSgp4ScreeningPanel.jsx')
Copy-Item -LiteralPath $component -Destination (Join-Path $backupDir 'ScreeningCoveragePanel.jsx')
Copy-Item -LiteralPath $css -Destination (Join-Path $backupDir 'screeningCoverage.css')
try {
  $updated = $original
  if ($updated -notmatch 'import ScreeningCoveragePanel from') {
    $updated = "import ScreeningCoveragePanel from './ScreeningCoveragePanel';`n" + $updated
  }
  if ($updated -notmatch '<ScreeningCoveragePanel\b') {
    $needle = '    </section>'
    $idx = $updated.LastIndexOf($needle)
    if ($idx -lt 0) { throw 'Screening panel insertion anchor not found.' }
    $updated = $updated.Insert($idx, "      <ScreeningCoveragePanel apiKey={apiKey} snapshotSha={snapshotSha} />`n")
  }
  [IO.File]::WriteAllText($panel, $updated, (New-Object System.Text.UTF8Encoding($false)))
  Push-Location $frontend
  try {
    & npm.cmd run build
    if ($LASTEXITCODE -ne 0) { throw "Vite build failed (exit code $LASTEXITCODE)" }
  } finally { Pop-Location }
  Write-Host "PASS: Screening UI installed. Backup: $backupDir" -ForegroundColor Green
} catch {
  Copy-Item -LiteralPath (Join-Path $backupDir 'RealSgp4ScreeningPanel.jsx') -Destination $panel -Force
  throw "Update rolled back: $($_.Exception.Message)"
}
