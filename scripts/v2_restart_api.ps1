# Restart only the API identified by the existing audited stop helper.
$ErrorActionPreference = 'Stop'
$workspace = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$python = Join-Path $workspace '.venv-v2\Scripts\python.exe'
$runs = Invoke-RestMethod -Uri 'http://127.0.0.1:7242/api/v2/runs?limit=1000' -TimeoutSec 5
if (@($runs | Where-Object { $_.status -in @('RUNNING','QUEUED') }).Count) {
    throw 'Active backtests exist; API not restarted'
}
& $python -B (Join-Path $PSScriptRoot 'v2_stop.py')
if ($LASTEXITCODE -ne 0) { throw 'API identity check/stop failed; nothing else started' }
$env:QUANTRADAR2_RUNTIME = Join-Path $workspace 'var\quantradar2'
$env:QUANTRADAR2_DATA_CONFIG = Join-Path $env:QUANTRADAR2_RUNTIME 'data-service.env'
$env:QUANTRADAR2_PORT = '7242'
$env:PYTHONUTF8 = '1'
$logs = Join-Path $env:QUANTRADAR2_RUNTIME 'logs'
Start-Process -FilePath $python -ArgumentList '-B',('"' + (Join-Path $PSScriptRoot 'v2_api.py') + '"') -WorkingDirectory $workspace -WindowStyle Hidden -RedirectStandardOutput (Join-Path $logs 'api-restart.stdout.log') -RedirectStandardError (Join-Path $logs 'api-restart.stderr.log')
