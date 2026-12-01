$ErrorActionPreference = "Stop"

$ProjectRoot = Split-Path -Parent $PSScriptRoot
$WorkerDir = Join-Path $ProjectRoot "cloudflare-worker"
$PythonExe = Join-Path $ProjectRoot ".venv\Scripts\python.exe"

if (-not (Test-Path $PythonExe)) {
    Set-Location $ProjectRoot
    python -m venv .venv
    & $PythonExe -m pip install -r requirements.txt
}

Set-Location $WorkerDir

if (-not (Test-Path (Join-Path $WorkerDir "node_modules"))) {
    Write-Host "Installing Wrangler CLI in cloudflare-worker..." -ForegroundColor Cyan
    & npm.cmd install
}

Write-Host "`nStep 1/5: Logging into Cloudflare (opens browser if not already signed in)..." -ForegroundColor Cyan
& npx.cmd wrangler whoami 2>$null | Out-Null
if ($LASTEXITCODE -ne 0) {
    & npx.cmd wrangler login
}

Write-Host "`nStep 2/5: Creating or locating Cloudflare D1 database 'phone-activity-db'..." -ForegroundColor Cyan
$DbId = $null
$ListJson = & npx.cmd wrangler d1 list --json 2>$null | Out-String
if ($ListJson) {
    try {
        $Dbs = $ListJson | ConvertFrom-Json
        $Existing = $Dbs | Where-Object { $_.name -eq "phone-activity-db" } | Select-Object -First 1
        if ($Existing -and $Existing.uuid) {
            $DbId = $Existing.uuid
        }
    } catch {}
}

if (-not $DbId) {
    $CreateOut = & npx.cmd wrangler d1 create phone-activity-db 2>&1 | Out-String
    Write-Host $CreateOut
    if ($CreateOut -match 'database_id\s*=\s*"([0-9a-fA-F-]+)"') {
        $DbId = $Matches[1]
    }
}

if (-not $DbId) {
    throw "Could not determine D1 database_id. Check Cloudflare output above."
}

$WranglerToml = Join-Path $WorkerDir "wrangler.toml"
$TomlText = Get-Content $WranglerToml -Raw
$TomlText = $TomlText -replace 'database_id\s*=\s*"[^"]*"', "database_id = `"$DbId`""
Set-Content -Path $WranglerToml -Value $TomlText -Encoding UTF8
Write-Host "Using D1 database_id: $DbId" -ForegroundColor Green

Write-Host "`nStep 3/5: Applying D1 database schema migrations..." -ForegroundColor Cyan
& npx.cmd wrangler d1 migrations apply phone-activity-db --remote

Write-Host "`nStep 4/5: Uploading API_KEY secret (matches your laptop config)..." -ForegroundColor Cyan
Set-Location $ProjectRoot
$ApiKey = & $PythonExe -c "from backend.config import load_config; print(load_config().api_key)"
Set-Location $WorkerDir
$ApiKey | & npx.cmd wrangler secret put API_KEY

Write-Host "`nStep 5/5: Deploying 24/7 Worker + Mobile PWA to Cloudflare..." -ForegroundColor Cyan
$DeployOut = & npx.cmd wrangler deploy 2>&1 | Out-String
Write-Host $DeployOut

$WorkerUrl = $null
if ($DeployOut -match '(https://[a-zA-Z0-9.-]+\.workers\.dev)') {
    $WorkerUrl = $Matches[1]
} else {
    $WorkerUrl = Read-Host "Enter the deployed *.workers.dev URL printed above"
}

Set-Location $ProjectRoot
& $PythonExe -c "from backend.config import load_config; c=load_config(); c.cloud_url='$WorkerUrl'.strip().rstrip('/'); c.cloud_api_key='$ApiKey'.strip(); c.save()"

Write-Host "`n==========================================================" -ForegroundColor Green
Write-Host " 24/7 Cloud Backend is LIVE!" -ForegroundColor Green
Write-Host "==========================================================" -ForegroundColor Green
Write-Host " 24/7 Phone URL    : $WorkerUrl/#key=$ApiKey" -ForegroundColor Yellow
Write-Host " API Key           : $ApiKey"
Write-Host " Next Step         : Run scripts\install_startup_sync.bat"
Write-Host "==========================================================" -ForegroundColor Green
