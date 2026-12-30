# Reuse the two installed viewer entries. No registration, new triggers or credentials.
[CmdletBinding()]
param(
    [string]$ProjectRoot = (Join-Path $PSScriptRoot '..\..'),
    [switch]$Stage
)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path -LiteralPath $ProjectRoot).Path
$python = (Resolve-Path -LiteralPath (Join-Path $root '.venv-v2\Scripts\pythonw.exe')).Path
$null = Resolve-Path -LiteralPath (Join-Path $root 'scripts\ops\v2_api.py')
$user = [Security.Principal.WindowsIdentity]::GetCurrent()
$entries = [ordered]@{ 'QuantRadar LAN Viewer 7243' = 'boot'; 'QuantRadar Local Viewer 7243' = 'login' }
$tasks = @()
foreach ($name in $entries.Keys) {
    $task = Get-ScheduledTask -TaskName $name -TaskPath '\'
    $mode = $entries[$name]
    $who = $task.Principal.UserId
    if ($who -notin @($user.Name, $user.User.Value, $env:USERNAME) -or $task.Principal.RunLevel -ne 'Limited') {
        throw "Unexpected account or privileges for $name"
    }
    if ($task.Actions.Count -ne 1 -or $task.Actions[0].Execute -ne $python -or
        $task.Actions[0].Arguments -notmatch '^-B (scripts/v2_lan\.py [0-9./]+|scripts/ops/v2_api\.py --startup (boot|login))$') {
        throw "Unexpected action for $name"
    }
    $boot = @($task.Triggers | Where-Object { $_.CimClass.CimClassName -eq 'MSFT_TaskBootTrigger' })
    $login = @($task.Triggers | Where-Object { $_.CimClass.CimClassName -eq 'MSFT_TaskLogonTrigger' })
    if ($boot.Count -ne 1 -or $login.Count -ne 1 -or $task.Triggers.Count -ne 2) {
        throw "Unexpected triggers for $name"
    }
    if ($task.State -eq 'Running') { throw "Stop $name before reconfiguring it" }
    $task.Actions[0].WorkingDirectory = $root
    $task.Actions[0].Arguments = "-B scripts/ops/v2_api.py --startup $mode"
    $boot[0].Enabled = ($mode -eq 'boot')
    $login[0].Enabled = ($mode -eq 'login')
    $task.Description = "QuantRadar2 TCP 7242 ($mode). Reuses the retired viewer task name."
    $task.Settings.Enabled = -not $Stage
    if ($mode -eq 'login') { $task.Principal.LogonType = 3 } # Interactive token of original user.
    $tasks += $task
}
foreach ($task in $tasks) {
    $saved = Set-ScheduledTask -InputObject $task -ErrorAction Stop
    if (-not $saved) { throw "Failed to update $($task.TaskName)" }
    $actual = Get-ScheduledTask -TaskName $saved.TaskName -TaskPath '\'
    if ($actual.Actions[0].Arguments -ne $task.Actions[0].Arguments -or
        $actual.Actions[0].WorkingDirectory -ne $root -or $actual.Settings.Enabled -ne (-not $Stage) -or
        $actual.Principal.LogonType -ne $task.Principal.LogonType -or
        ($actual.Triggers.Enabled -join ',') -ne ($task.Triggers.Enabled -join ',')) {
        throw "Verification failed for $($saved.TaskName)"
    }
    [pscustomobject]@{ Name = $saved.TaskName; Port = 7242; State = $actual.State
        Mode = $entries[$saved.TaskName]; UserType = $actual.Principal.LogonType }
}
