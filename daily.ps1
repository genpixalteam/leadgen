param(
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$ArgsList = @()
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$PythonExe = Join-Path $Root ".venv\Scripts\python.exe"
$DailyPy = Join-Path $Root "daily_leads.py"

& $PythonExe $DailyPy @ArgsList
exit $LASTEXITCODE
