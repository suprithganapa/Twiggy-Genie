# (Re)start the development API on :8000. Stops a process on that port only if it is this project's own server.
$root = Split-Path $PSScriptRoot -Parent
$log = Join-Path $root '.dev-server.log'
foreach ($c in Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue) {
    $p = Get-CimInstance Win32_Process -Filter "ProcessId=$($c.OwningProcess)"
    if ($p.CommandLine -notlike "*app.main:app*") { Write-Error "Port 8000 is used by: $($p.CommandLine)"; exit 1 }
    Stop-Process -Id $p.ProcessId -Force
}
Start-Sleep -Milliseconds 500
$env:PYTHONUTF8 = '1'
$python = Join-Path $root 'backend\.venv\Scripts\python.exe'
Start-Process $python -ArgumentList '-m', 'uvicorn', 'app.main:app', '--port', '8000', '--log-level', 'warning' `
    -WorkingDirectory (Join-Path $root 'backend') -WindowStyle Hidden -RedirectStandardError $log -RedirectStandardOutput "$log.out"
foreach ($i in 1..80) {
    try { (Invoke-RestMethod http://127.0.0.1:8000/api/health -TimeoutSec 1) | ConvertTo-Json -Compress; exit 0 } catch { Start-Sleep -Milliseconds 300 }
}
Get-Content $log -Tail 20; exit 1
