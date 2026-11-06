param(
    [Parameter(Mandatory)]
    [ValidateSet('development', 'validation')]
    [string]$Phase,
    [Parameter(Mandatory)]
    [string]$Output
)

$ErrorActionPreference = 'Stop'
$Study = Split-Path $PSScriptRoot -Parent
$Repo = (Resolve-Path (Join-Path $Study '../../..')).Path
$Data = Join-Path $Study 'data'
$Inputs = @('--spx', "$Data/spx.csv", '--ndx', "$Data/ndx.csv")
foreach ($Code in @('513500', '159612', '513650', '159655')) {
    $Inputs += @('--etf', $Code, 'spx', "$Data/$Code.csv")
}
foreach ($Code in @('513100', '159941', '513300', '159696', '159501')) {
    $Inputs += @('--etf', $Code, 'ndx', "$Data/$Code.csv")
}
& "$Repo/.venv-v2/Scripts/python.exe" "$Study/loop.py" $Phase @Inputs --output $Output
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
