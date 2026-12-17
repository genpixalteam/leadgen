param(
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$ArgsList = @()
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$PythonExe = @(
    (Join-Path $Root ".venv\Scripts\python.exe"),
    (Join-Path $Root ".venv/bin/python")
) | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $PythonExe) {
    $cmd = Get-Command python, python3 -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($cmd) { $PythonExe = $cmd.Source }
}
if (-not $PythonExe) { throw "Python not found. Create .venv or install Python." }
$DailyPy = Join-Path $Root "daily_leads.py"

& $PythonExe $DailyPy @ArgsList
exit $LASTEXITCODE
