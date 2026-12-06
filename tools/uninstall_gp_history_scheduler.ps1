$ErrorActionPreference = 'Stop'
$taskName = 'OrbitGuard-GP-Temporal-History'
$existing = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
if ($existing) {
    Unregister-ScheduledTask -TaskName $taskName -Confirm:$false
    Write-Host 'Removed scheduled collector task. Historical SQLite data remains untouched.'
} else {
    Write-Host 'No OrbitGuard GP history scheduler task exists.'
}
