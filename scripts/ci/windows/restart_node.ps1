# INSTALLED COPY ONLY (-Root). Restart the DB owner (native node server :3001 + collector :8888) between
# persistence seed and verify (B1): owners found / stopped via services/core/platform_compat
# (_listener_pids, kill_port_listeners), ports asserted free, started again, new :3001 PID != old.
param([Parameter(Mandatory=$true)][string]$Root)
$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$py = Join-Path $Root '.venv\Scripts\python.exe'
$services = Join-Path $Root 'services'

function Invoke-Compat([string]$Code) {
    $full = "import sys; sys.path.insert(0, r'$services'); from core.platform_compat import _listener_pids, kill_port_listeners; $Code"
    $o = & $py -c $full
    if ($LASTEXITCODE -ne 0) { throw "platform_compat call failed: $Code" }
    return $o
}

$old = [int](Invoke-Compat "p = _listener_pids(3001); print(p[0] if p else 0)")
if ($old -eq 0) { throw 'no listener on 3001 before restart' }
Write-Host "[INFO] node server :3001 pid $old; stopping 3001/8888 owners"
Invoke-Compat "print(kill_port_listeners(3001), kill_port_listeners(8888))" | Write-Host
$stop = (Get-Date).AddSeconds(30)
do {
    Start-Sleep -Seconds 2
    & (Join-Path $here 'assert_ports_free.ps1') -Ports 3001, 8888 | Out-Null
    $free = ($LASTEXITCODE -eq 0)
} while (-not $free -and (Get-Date) -lt $stop)
& (Join-Path $here 'assert_ports_free.ps1') -Ports 3001, 8888
if ($LASTEXITCODE -ne 0) { throw '3001/8888 still busy after kill' }

& (Join-Path $here 'start_services.ps1') -Root $Root -NodeOnly
if ($LASTEXITCODE -ne 0) { throw 'node server/collector did not come back' }
$new = [int](Invoke-Compat "p = _listener_pids(3001); print(p[0] if p else 0)")
Write-Host "[INFO] node server :3001 pid old $old new $new"
if ($new -eq 0 -or $new -eq $old) { throw "node server not restarted (old $old, new $new)" }
exit 0
