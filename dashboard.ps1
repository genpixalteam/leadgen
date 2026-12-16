$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$PythonExe = Join-Path $Root ".venv\Scripts\python.exe"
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
