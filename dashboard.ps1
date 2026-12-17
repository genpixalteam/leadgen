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
$ServerPy = Join-Path $Root "server.py"
$UiDir = Join-Path $Root "ui"

$apiProc = Start-Process -FilePath $PythonExe -ArgumentList $ServerPy -PassThru -NoNewWindow
Write-Host "Started Leadgen API (PID $($apiProc.Id)) on http://127.0.0.1:8787"
Write-Host "Starting Vite UI on http://localhost:5173 ..."

try {
    Push-Location $UiDir
    npm run dev
} finally {
    Pop-Location
    if ($apiProc -and -not $apiProc.HasExited) {
        Stop-Process -Id $apiProc.Id -Force -ErrorAction SilentlyContinue
    }
}
