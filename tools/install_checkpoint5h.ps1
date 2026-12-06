# Safe, minimal installer. Run after extracting the ZIP into the ORBITGUARD root.
# Updates only frontend/src/App.jsx, keeps a backup, and stops if anchors differ.
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$appPath = Join-Path $projectRoot 'frontend\src\App.jsx'
$componentPath = Join-Path $projectRoot 'frontend\src\ResearchCdmPanel.jsx'
if (!(Test-Path $appPath)) { throw "App.jsx not found: $appPath" }
if (!(Test-Path $componentPath)) { throw "Panel not found. Extract ZIP into the ORBITGUARD root first." }

$content = [System.IO.File]::ReadAllText($appPath)
if ($content.Contains("import ResearchCdmPanel from './ResearchCdmPanel';")) {
    Write-Host 'ResearchCdmPanel already imported. No changes made.'
    exit 0
}
$importAnchor = "import RealGpCatalogPanel from './RealGpCatalogPanel';"
$panelAnchor = '<RealGpCatalogPanel apiKey={activeKeys[selected]} />'
$importCount = ([regex]::Matches($content, [regex]::Escape($importAnchor))).Count
$panelCount = ([regex]::Matches($content, [regex]::Escape($panelAnchor))).Count
if ($importCount -ne 1 -or $panelCount -ne 1) {
    throw "App.jsx differs from the reviewed layout. No changes made. Import anchors: $importCount; panel anchors: $panelCount."
}
$newline = if ($content.Contains("`r`n")) { "`r`n" } else { "`n" }
$patched = $content.Replace($importAnchor, $importAnchor + $newline + "import ResearchCdmPanel from './ResearchCdmPanel';")
$patched = $patched.Replace($panelAnchor, $panelAnchor + $newline + '            <ResearchCdmPanel apiKey={activeKeys[selected]} />')
$backupPath = "$appPath.before5h"
if (Test-Path $backupPath) { throw "Backup already exists: $backupPath. Refusing to overwrite." }
Copy-Item $appPath $backupPath
[System.IO.File]::WriteAllText($appPath, $patched, [System.Text.UTF8Encoding]::new($false))
Write-Host "Checkpoint 5H panel added. Backup: $backupPath"
Write-Host 'If the panel request returns 404, inspect frontend/vite.config.js for the /api/v1/cdm proxy.'
