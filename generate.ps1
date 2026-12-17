param(
    [string]$Market = "Vadodara, Gujarat, India",
    [string]$Vertical = "web_design",
    [string]$Name = "",
    [int]$Limit = 0,
    [string[]]$Category = @(),
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$ExtraArgs = @()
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
$ExportsDir = Join-Path $Root "data\exports"

if (-not (Test-Path $ExportsDir)) {
    New-Item -ItemType Directory -Path $ExportsDir -Force | Out-Null
}

if ([string]::IsNullOrWhiteSpace($Name)) {
    $safeMarket = ($Market -replace '[^a-zA-Z0-9]+', '_').Trim('_').ToLower()
    if ([string]::IsNullOrWhiteSpace($safeMarket)) { $safeMarket = "leads" }
    $stamp = Get-Date -Format "yyyyMMdd_HHmmss"
    $Name = "${safeMarket}_${Vertical}_${stamp}"
}

$OutStem = Join-Path $ExportsDir $Name

$cmdArgs = @(
    "--vertical", $Vertical,
    "--market", $Market,
    "--out", $OutStem,
    "--format", "json",
    "--deep-contacts"
)
$env:LEADGEN_EMAIL_CONTACT_CRAWL = "1"

if ($Limit -gt 0) {
    $cmdArgs += @("--limit", $Limit.ToString())
}

if ($Category.Count -gt 0) {
    $cmdArgs += "--category"
    $cmdArgs += $Category
}

if ($ExtraArgs.Count -gt 0) {
    $cmdArgs += $ExtraArgs
}

Write-Host "Running: $PythonExe -m leadgen $($cmdArgs -join ' ')"
& $PythonExe -m leadgen @cmdArgs
if ($LASTEXITCODE -ne 0) {
    exit $LASTEXITCODE
}

Write-Host ""
Write-Host "Generated files:"
Write-Host "  $OutStem.xlsx"
Write-Host "  ${OutStem}_crm.csv"
Write-Host "  $OutStem.json"
