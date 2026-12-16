param(
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$ArgsList = @()
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$PythonExe = Join-Path $Root ".venv\Scripts\python.exe"
$MailerPy = Join-Path $Root "mailer.py"

& $PythonExe $MailerPy @ArgsList
exit $LASTEXITCODE
