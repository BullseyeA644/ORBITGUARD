# OrbitGuard GP temporal history: non-administrator, current-user scheduled task.
# Daily triggers at 01:10, 07:10, 13:10, 19:10 local Windows time.
# Runs only while this Windows user is signed in; does not wake the computer.
$ErrorActionPreference = 'Stop'
$taskName = 'OrbitGuard-GP-Temporal-History'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$backend = Join-Path $root 'backend'
$python = Join-Path $backend 'venv\Scripts\python.exe'
$collector = Join-Path $backend 'collect_gp_temporal.py'
$historyService = Join-Path $backend 'app\services\gp_temporal_consistency.py'

foreach ($f in @($python, $collector, $historyService)) {
    if (-not (Test-Path -LiteralPath $f -PathType Leaf)) {
        throw "Required file missing: $f. Extract the ZIP into the ORBITGUARD root."
    }
}
if (-not (Get-Command Register-ScheduledTask -ErrorAction SilentlyContinue)) {
    throw 'Windows ScheduledTasks module is unavailable. Run in Windows PowerShell 5.1.'
}

Write-Host 'Checking GP collector before scheduling...'
& $python $collector --self-test
if ($LASTEXITCODE -ne 0) { throw 'Collector self-test failed. Scheduled task not installed.' }

$existing = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
if ($existing) {
    $prior = @($existing.Actions)[0]
    if ($prior.Execute -ne $python -or $prior.Arguments -notlike '*collect_gp_temporal.py*') {
        throw "Task name already belongs to another action: $taskName. No changes made."
    }
}

# Multiple daily triggers keep the schedule recurring without an expiry date.
$triggers = @(
    New-ScheduledTaskTrigger -Daily -At ([datetime]::Today.AddHours(1).AddMinutes(10))
    New-ScheduledTaskTrigger -Daily -At ([datetime]::Today.AddHours(7).AddMinutes(10))
    New-ScheduledTaskTrigger -Daily -At ([datetime]::Today.AddHours(13).AddMinutes(10))
    New-ScheduledTaskTrigger -Daily -At ([datetime]::Today.AddHours(19).AddMinutes(10))
)
$action = New-ScheduledTaskAction -Execute $python -Argument ('"' + $collector + '"') -WorkingDirectory $backend
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 3) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
$userId = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$principal = New-ScheduledTaskPrincipal -UserId $userId -LogonType Interactive -RunLevel Limited
$description = 'OrbitGuard: four daily captures of new CelesTrak STATIONS GP revisions into local SQLite. Research only.'
Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $triggers `
    -Settings $settings -Principal $principal -Description $description -Force | Out-Null

Write-Host 'Task installed for current signed-in user:' $taskName
Write-Host 'Daily times (Windows local): 01:10, 07:10, 13:10, 19:10'
Write-Host 'No API keys or passwords are saved by this task.'
Write-Host 'Running one capture now...'
& $python $collector
if ($LASTEXITCODE -ne 0) {
    Write-Warning 'Initial capture failed, but the scheduled task remains installed. Check your internet connection and the log.'
}
Write-Host 'Collection log:' (Join-Path $backend 'data\gp_temporal_capture_log.jsonl')
Write-Host 'Verify: Get-ScheduledTask -TaskName OrbitGuard-GP-Temporal-History'
