# Start one local backend. Does not edit .env and does not print secrets.
# There is no simulated model mode. The process uses the provider configured in .env.
$ErrorActionPreference = "Stop"
$root = Resolve-Path (Join-Path $PSScriptRoot "..")
Set-Location $root

$port = 18765
$envFile = Join-Path $root ".env"
if (Test-Path $envFile) {
    $match = Select-String -Path $envFile -Pattern "^BACKEND_PORT=\s*(\d+)\s*$" | Select-Object -First 1
    if ($match) {
        $port = [int]$match.Matches[0].Groups[1].Value
    }
}

$listeners = netstat -ano | Select-String -Pattern "LISTENING" | Select-String -Pattern ":$port\s"
if ($listeners) {
    Write-Host "Port $port is already in use. Stop that backend before starting another one."
    exit 1
}

$env:APP_ENV = "development"
$env:BACKEND_PORT = "$port"

$python = Join-Path $root "backend\.venv\Scripts\python.exe"
if (-not (Test-Path $python)) {
    $python = "python"
}

Write-Host "Backend on http://127.0.0.1:$port"
Write-Host "Frontend should use NEXT_PUBLIC_API_URL=http://127.0.0.1:$port"
& $python -m uvicorn app.main:app --app-dir (Join-Path $root "backend") --host 127.0.0.1 --port $port
