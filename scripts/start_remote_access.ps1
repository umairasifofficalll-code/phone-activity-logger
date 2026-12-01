$ErrorActionPreference = "Stop"

$ProjectRoot = Split-Path -Parent $PSScriptRoot
Set-Location $ProjectRoot

$PythonExe = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $PythonExe)) {
    Write-Host "Creating Python virtual environment..." -ForegroundColor Yellow
    python -m venv .venv
    & $PythonExe -m pip install -r requirements.txt
}

$Cloudflared = Get-Command cloudflared -ErrorAction SilentlyContinue
if (-not $Cloudflared) {
    Write-Host "`ncloudflared is not installed." -ForegroundColor Yellow
    Write-Host "Install command: winget install Cloudflare.cloudflared" -ForegroundColor Cyan
    $choice = Read-Host "Would you like to install cloudflared now via winget? (y/n)"
    if ($choice -match "^[yY]") {
        winget install Cloudflare.cloudflared --accept-package-agreements --accept-source-agreements
        $env:Path = [System.Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [System.Environment]::GetEnvironmentVariable("Path", "User")
        $Cloudflared = Get-Command cloudflared -ErrorAction SilentlyContinue
    }
    if (-not $Cloudflared) {
        Write-Host "Cannot start remote tunnel without cloudflared. Exiting." -ForegroundColor Red
        exit 1
    }
}

Write-Host "Starting Phone Activity Logger backend..." -ForegroundColor Cyan
$BackendProc = Start-Process -FilePath $PythonExe `
    -ArgumentList "-m", "uvicorn", "backend.app:app", "--host", "0.0.0.0", "--port", "8765" `
    -WorkingDirectory $ProjectRoot `
    -PassThru `
    -WindowStyle Minimized

$TunnelProc = $null
$TunnelLog = Join-Path $ProjectRoot "data\cloudflared.log"
New-Item -ItemType Directory -Force -Path (Join-Path $ProjectRoot "data") | Out-Null
if (Test-Path $TunnelLog) { Remove-Item $TunnelLog -Force }

try {
    # Wait for local server health
    $ready = $false
    for ($i = 0; $i -lt 30; $i++) {
        try {
            $resp = Invoke-RestMethod -Uri "http://127.0.0.1:8765/api/health" -TimeoutSec 2
            if ($resp.status -eq "ok") {
                $ready = $true
                break
            }
        } catch {
            Start-Sleep -Milliseconds 500
        }
    }

    if (-not $ready) {
        throw "Backend server failed to start on port 8765."
    }

    Write-Host "Starting Cloudflare Tunnel (works across mobile data & different Wi-Fi networks)..." -ForegroundColor Cyan
    $TunnelProc = Start-Process -FilePath $Cloudflared.Source `
        -ArgumentList "tunnel", "--url", "http://127.0.0.1:8765", "--logfile", $TunnelLog `
        -WorkingDirectory $ProjectRoot `
        -PassThru `
        -WindowStyle Minimized

    $PublicUrl = $null
    for ($i = 0; $i -lt 40; $i++) {
        if (Test-Path $TunnelLog) {
            $content = Get-Content $TunnelLog -Raw -ErrorAction SilentlyContinue
            if ($content -match "(https://[a-zA-Z0-9-]+\.trycloudflare\.com)") {
                $PublicUrl = $Matches[1]
                break
            }
        }
        Start-Sleep -Milliseconds 500
    }

    if (-not $PublicUrl) {
        throw "Timed out waiting for Cloudflare Tunnel URL. Check data\cloudflared.log."
    }

    $body = @{ public_url = $PublicUrl } | ConvertTo-Json
    Invoke-RestMethod -Uri "http://127.0.0.1:8765/api/admin/public-url" `
        -Method Post `
        -ContentType "application/json" `
        -Body $body | Out-Null

    $Pairing = Invoke-RestMethod -Uri "http://127.0.0.1:8765/api/pairing-info"

    Write-Host "`n==========================================================" -ForegroundColor Green
    Write-Host " Phone Activity Logger is LIVE across all networks!" -ForegroundColor Green
    Write-Host "==========================================================" -ForegroundColor Green
    Write-Host " Public Tunnel URL : $PublicUrl"
    Write-Host " Phone Pairing URL : $($Pairing.pairing_url)" -ForegroundColor Yellow
    Write-Host " Excel Output File : $($Pairing.excel_path)"
    Write-Host "==========================================================" -ForegroundColor Green
    Write-Host "Opening laptop dashboard with QR code. Press Ctrl+C or close this window to stop."

    Start-Process "http://127.0.0.1:8765"

    while (-not $BackendProc.HasExited -and -not $TunnelProc.HasExited) {
        Start-Sleep -Seconds 2
    }
}
finally {
    Write-Host "`nShutting down tunnel and backend server..." -ForegroundColor Yellow
    if ($TunnelProc -and -not $TunnelProc.HasExited) { Stop-Process -Id $TunnelProc.Id -Force -ErrorAction SilentlyContinue }
    if ($BackendProc -and -not $BackendProc.HasExited) { Stop-Process -Id $BackendProc.Id -Force -ErrorAction SilentlyContinue }
}
