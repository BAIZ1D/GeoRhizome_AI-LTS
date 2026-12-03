# INSTALLED COPY ONLY (-Root). G4 + G5 (native) inside the single run_stack step:
#   1. hard-kill the launcher cmd.exe (taskkill /F, no /T: harsher than closing with X, children get no
#      CTRL_CLOSE) -> within 60 s the watchdog must free the model ports, record `compose down` in
#      .georhizome via the docker shim and log "teardown complete";
#   2. restart the DB owner (restart_node.ps1, B1);
#   3. relaunch through the desktop shortcut, wait for services, persistence verify.
# -ConhostVariant: optional extra run that kills the launcher's conhost.exe instead (closer to X, A3);
# informational only, never fails the phase. It kills the relaunched launcher, so the keypress-path
# assertions in run_stack will not hold in that run: use it only in a dedicated diagnostic run.
param(
    [Parameter(Mandatory=$true)][string]$Root,
    [switch]$ConhostVariant
)
$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$repo = Split-Path -Parent (Split-Path -Parent (Split-Path -Parent $here))
$gr = Join-Path $env:USERPROFILE '.georhizome'
$logs = Join-Path $gr 'logs'
$art = Join-Path $env:RUNNER_TEMP 'lifecycle-artifacts'
$shimLog = Join-Path $art 'docker-shim-stack.log'
$wdLog = Join-Path $logs 'watchdog.log'
$py = Join-Path $Root '.venv\Scripts\python.exe'
New-Item -ItemType Directory -Force -Path $art | Out-Null

# Model-service ports from the one definition (georhizome_setup.WATCHDOG_PORTS), not retyped.
$ports = @((& $py -c "import sys; sys.path.insert(0, r'$(Join-Path $Root 'installers')'); import georhizome_setup as g; print(' '.join(map(str, g.WATCHDOG_PORTS)))").Trim() -split ' ' | ForEach-Object { [int]$_ })
if ($ports.Count -lt 1) { throw 'could not read WATCHDOG_PORTS' }

function Get-DownCount {
    if (-not (Test-Path $shimLog)) { return 0 }
    return @(Get-Content $shimLog | Where-Object { $_ -like "$gr|compose down*" }).Count
}
function Get-TeardownCount {
    if (-not (Test-Path $wdLog)) { return 0 }
    return @(Get-Content $wdLog | Where-Object { $_ -match 'teardown complete' }).Count
}
function Wait-Teardown([int]$DownBefore, [int]$TdBefore) {
    $stop = (Get-Date).AddSeconds(60)
    while ((Get-Date) -lt $stop) {
        & (Join-Path $here 'assert_ports_free.ps1') -Ports $ports | Out-Null
        $free = ($LASTEXITCODE -eq 0)
        if ($free -and (Get-DownCount) -gt $DownBefore -and (Get-TeardownCount) -gt $TdBefore) { return $true }
        Start-Sleep -Seconds 3
    }
    return $false
}

# 1. Hard kill of the launcher.
$batPid = [int]((Get-Content (Join-Path $logs 'bat.pid') | Select-Object -First 1).Trim())
$downBefore = Get-DownCount
$tdBefore = Get-TeardownCount
Write-Host "[INFO] hard-killing launcher cmd.exe pid $batPid (force, launcher only, children left to the watchdog)"
taskkill /F /PID $batPid
$ok = Wait-Teardown $downBefore $tdBefore
& (Join-Path $here 'assert_ports_free.ps1') -Ports $ports
$portsRc = $LASTEXITCODE
Copy-Item $wdLog $art -Force -ErrorAction SilentlyContinue
if (-not $ok -or $portsRc -ne 0) {
    Write-Host "[FAIL] teardown after launcher kill: ports rc $portsRc, compose down $(Get-DownCount) (before $downBefore), teardown complete $(Get-TeardownCount) (before $tdBefore)"
    if (Test-Path $wdLog) { Get-Content -Tail 30 $wdLog }
    if (Test-Path $shimLog) { Get-Content $shimLog }
    exit 1
}
Write-Host "[OK] X-close teardown: ports $($ports -join ',') free, compose down recorded in $gr, watchdog teardown complete"

# 2. Restart the DB owner.
& (Join-Path $here 'restart_node.ps1') -Root $Root
if ($LASTEXITCODE -ne 0) { exit 1 }

# 3. Relaunch through the shortcut and verify persistence.
& (Join-Path $here 'launch_shortcut.ps1') -Tag '2'
& (Join-Path $here 'start_services.ps1') -Root $Root -ReadyOnly
if ($LASTEXITCODE -ne 0) { exit 1 }
& node (Join-Path $repo 'scripts\ci\persistence_check.mjs') --phase verify --state (Join-Path $art 'persistence_state.json') --base 'http://127.0.0.1:3001'
if ($LASTEXITCODE -ne 0) { Write-Host '[FAIL] persistence verify after restart'; exit 1 }
Write-Host '[OK] workspace + chat persisted across launcher kill, node restart and relaunch'

if ($ConhostVariant) {
    # Informational (A3): kill the launcher's conhost.exe; reported, never gating.
    try {
        $downBefore = Get-DownCount
        $tdBefore = Get-TeardownCount
        $batPid = [int]((Get-Content (Join-Path $logs 'bat.pid') | Select-Object -First 1).Trim())
        $con = Get-CimInstance Win32_Process -Filter "ParentProcessId = $batPid AND Name = 'conhost.exe'" | Select-Object -First 1
        if ($con) {
            Stop-Process -Id $con.ProcessId -Force
            $r = Wait-Teardown $downBefore $tdBefore
            Write-Host "[INFO] informational conhost variant: teardown observed = $r"
        } else {
            Write-Host '[INFO] informational conhost variant: launcher has no own conhost.exe (redirected I/O); skipped'
        }
    } catch {
        Write-Host "[INFO] informational conhost variant failed: $($_.Exception.Message)"
    }
}
exit 0
