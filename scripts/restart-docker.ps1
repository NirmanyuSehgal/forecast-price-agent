# restart-docker.ps1
# Full reset for the flaky Docker Desktop engine on Windows.
#
# Symptoms this fixes:
#   - `docker ps` works but `docker run` / `docker compose up` hang on create
#   - "container name already in use" for a container that does not exist
#   - daemon drops mid-build ("error reading from server: EOF")
#
# Usage:
#   powershell -ExecutionPolicy Bypass -File scripts/restart-docker.ps1
# Optionally pass a timeout in seconds:  ... -TimeoutSeconds 300

param(
    [int]$TimeoutSeconds = 300
)

$ErrorActionPreference = "Continue"
$dockerExe = "C:\Program Files\Docker\Docker\Docker Desktop.exe"

Write-Host "Stopping Docker Desktop..."
try { & $dockerExe --quit 2>$null } catch {}
Start-Sleep -Seconds 10

$procs = @("Docker Desktop", "com.docker.backend", "com.docker.build", "vpnkit", "wsl-vpnkit", "docker")
foreach ($name in $procs) {
    Get-Process -Name $name -ErrorAction SilentlyContinue | ForEach-Object {
        Stop-Process -Id $_.Id -Force -ErrorAction SilentlyContinue
    }
}
Start-Sleep -Seconds 5

Write-Host "Shutting down WSL..."
wsl --shutdown 2>$null
Start-Sleep -Seconds 5

Write-Host "Starting Docker Desktop..."
Start-Process $dockerExe

$deadline = (Get-Date).AddSeconds($TimeoutSeconds)
$ok = $false
while ((Get-Date) -lt $deadline) {
    docker info 2>$null | Select-String -Pattern "Server Version" | Out-Null
    if ($LASTEXITCODE -eq 0) {
        $ok = $true
        break
    }
    Start-Sleep -Seconds 3
}

if ($ok) {
    Write-Host "Docker daemon is up."
} else {
    Write-Host "ERROR: daemon did not come up within ${TimeoutSeconds}s." -ForegroundColor Red
    exit 1
}
