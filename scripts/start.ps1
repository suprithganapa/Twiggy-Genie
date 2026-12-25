# Everything needed to open the app: database, dataset, dependencies, migrations, web build, API.
# Safe to run again. Use -Rebuild after changing the frontend.
param([switch]$Rebuild)
$root = Split-Path $PSScriptRoot -Parent
function Assert-Step($name) { if ($LASTEXITCODE -ne 0) { Write-Host "Stopped at: $name" -ForegroundColor Red; exit 1 } }

docker info --format '{{.ServerVersion}}' | Out-Null
if ($LASTEXITCODE -ne 0) { Write-Host 'Docker is not running. Open Docker Desktop, wait until it is ready, then try again.' -ForegroundColor Red; exit 1 }
docker compose -f "$root\docker-compose.yml" up -d --wait db; Assert-Step 'database'

Push-Location "$root\backend"
try {
    if (-not (Test-Path .venv)) { uv sync; Assert-Step 'Python packages' }
    & .\.venv\Scripts\python.exe ..\scripts\get_data.py; Assert-Step 'dataset'
    & .\.venv\Scripts\alembic.exe upgrade head; Assert-Step 'migrations'
} finally { Pop-Location }

if ($Rebuild -or -not (Test-Path "$root\frontend\dist\index.html")) {
    Push-Location "$root\frontend"
    try {
        if (-not (Test-Path node_modules)) { npm ci; Assert-Step 'web packages' }
        npm run build; Assert-Step 'web build'
    } finally { Pop-Location }
}
& "$PSScriptRoot\dev.ps1"
if ($LASTEXITCODE -eq 0) { Write-Host 'Ready: http://localhost:8000' -ForegroundColor Green }
exit $LASTEXITCODE
