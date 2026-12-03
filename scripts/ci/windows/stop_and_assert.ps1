# INSTALLED COPY ONLY (-Root), never the git checkout.
# Teardown via the bat stop flag (D-05), then kill node server/collector (bat does not own them), assert ports free.
param([Parameter(Mandatory=$true)][string]$Root)
$ErrorActionPreference = 'Continue'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$gr = Join-Path $env:USERPROFILE '.georhizome'
$logs = Join-Path $gr 'logs'
New-Item -ItemType File -Force -Path (Join-Path $gr 'stop.flag') | Out-Null

$batPid = $null
$pidFile = Join-Path $logs 'bat.pid'
if (Test-Path $pidFile) { $batPid = [int]((Get-Content $pidFile | Select-Object -First 1).Trim()) }
$stop = (Get-Date).AddSeconds(180)
$done = $false
while ((Get-Date) -lt $stop) {
    $alive = $false
    if ($batPid) { $alive = [bool](Get-Process -Id $batPid -ErrorAction SilentlyContinue) }
    if (-not $alive) { $done = $true; break }
    Start-Sleep -Seconds 3
}
if (-not $done) { Write-Host "[WARN] bat still running after 180 s; forcing" ; if ($batPid) { taskkill /F /T /PID $batPid | Out-Null } }
# Newest launcher log (bat.out, or bat-2.out after the 17-04 relaunch).
$out = (Get-ChildItem $logs -Filter 'bat*.out' -ErrorAction SilentlyContinue | Sort-Object LastWriteTime | Select-Object -Last 1).FullName
if ($out -and (Test-Path $out) -and (Select-String -Path $out -Pattern '\[SUCCESS\]' -Quiet)) { Write-Host "[OK] bat reported [SUCCESS] shutdown" }
else { Write-Host "[WARN] bat shutdown [SUCCESS] marker not found in bat.out" }

foreach ($p in @(3001, 8888, 3000)) {
    $hits = netstat -ano | Select-String -Pattern (":$p\s+.*LISTENING")
    foreach ($h in $hits) {
        $owner = ($h.Line.Trim() -split '\s+')[-1]
        Write-Host "[INFO] killing PID $owner on port $p"
        taskkill /F /T /PID $owner | Out-Null
    }
}
Start-Sleep -Seconds 3
& (Join-Path $here 'assert_ports_free.ps1')
$rc = $LASTEXITCODE
if ($rc -ne 0) {
    Write-Host "[FAIL] remaining listeners:"
    netstat -ano | Select-String 'LISTENING' | Select-String -Pattern ':(3000|3001|800[0-4]|8888)\s'
}
exit $rc
