# Stop the API on :8000, only if it is this project's own server. Add -Database to stop PostgreSQL too (data is kept).
param([switch]$Database)
$root = Split-Path $PSScriptRoot -Parent
$found = $false
foreach ($c in Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue) {
    $p = Get-CimInstance Win32_Process -Filter "ProcessId=$($c.OwningProcess)"
    if ($p.CommandLine -like "*app.main:app*") { Stop-Process -Id $p.ProcessId -Force; $found = $true; "API stopped." }
    else { "Port 8000 belongs to another program, left alone: $($p.Name)" }
}
if (-not $found) { "No Twiggy Genie API was running on port 8000." }
if ($Database) { docker compose -f (Join-Path $root 'docker-compose.yml') stop }
