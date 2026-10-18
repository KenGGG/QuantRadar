param(
    [string]$Time = '17:00',
    [switch]$Remove,
    [switch]$Preview
)
$ErrorActionPreference = 'Stop'
$taskName = 'QuantRadar2-DataHealth'
if ($Remove) {
    Unregister-ScheduledTask -TaskName $taskName -Confirm:$false
    return
}
$workspace = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$python = Join-Path $workspace '.venv-v2\Scripts\python.exe'
if (Test-Path -LiteralPath (Join-Path $workspace '.venv-v2\Scripts\pythonw.exe')) {
    $python = Join-Path $workspace '.venv-v2\Scripts\pythonw.exe'
}
$script = Join-Path $workspace 'scripts\v2_data_check.py'
if (-not (Test-Path -LiteralPath $python)) { throw 'QuantRadar Python environment missing' }
$arguments = '-B "' + $script + '" --scheduled'
if ($Preview) {
    [pscustomobject]@{Task=$taskName;Python=$python;Arguments=$arguments;Time=$Time;WorkingDirectory=$workspace;DownloadsData=$false}
    return
}
if (Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue) { throw 'Task exists; inspect it before replacing' }
$action = New-ScheduledTaskAction -Execute $python -Argument $arguments -WorkingDirectory $workspace
$trigger = New-ScheduledTaskTrigger -Daily -At $Time
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 10)
$user = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Description 'Read-only QMT research-pool data health check; no downloads or trading'
