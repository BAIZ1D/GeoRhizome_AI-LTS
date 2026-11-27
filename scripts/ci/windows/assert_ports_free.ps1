# Asserts no process is LISTENING on the CI ports (Pitfall 14). Exit 1 on any hit.
param([int[]]$Ports = @(3000, 3001, 8000, 8001, 8002, 8003, 8004, 8888))
$ErrorActionPreference = 'Stop'
$busy = 0
$lines = netstat -ano
foreach ($p in $Ports) {
    $hits = $lines | Select-String -Pattern (":$p\s+.*LISTENING")
    foreach ($h in $hits) {
        $owner = ($h.Line.Trim() -split '\s+')[-1]
        Write-Host "[FAIL] port $p is LISTENING (PID $owner): $($h.Line.Trim())"
        $busy = 1
    }
}
if ($busy -ne 0) { exit 1 }
Write-Host "[OK] ports free: $($Ports -join ',')"
exit 0
