# Runs launch (desktop shortcut target) -> start -> E2E -> OCR assertion -> reranker metadata -> measurement
# -> persistence seed -> X-close/restart/verify (17-04) -> keypress teardown inside ONE
# workflow step. The Actions runner kills every process started by a step when that step ends
# (observed in run 4: bat, node, collector and all python services were dead one step later),
# so the whole stack lifecycle must live in a single step. Teardown always runs last.
# Run from the repository workspace root; services run from the installed copy (-Root).
param([Parameter(Mandatory=$true)][string]$Root)
$ErrorActionPreference = 'Continue'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$logs = Join-Path $env:USERPROFILE '.georhizome\logs'
$failures = New-Object System.Collections.ArrayList
$art = Join-Path $env:RUNNER_TEMP 'lifecycle-artifacts'
New-Item -ItemType Directory -Force -Path $art | Out-Null
$gr = Join-Path $env:USERPROFILE '.georhizome'

function Invoke-Phase([string]$Name, [scriptblock]$Body) {
    Write-Host "::group::$Name"
    $global:LASTEXITCODE = 0
    $rc = 0
    try {
        & $Body | Out-Host
        if ($LASTEXITCODE -ne 0) { $rc = $LASTEXITCODE }
    } catch {
        Write-Host "[ERROR] $Name : $($_.Exception.Message)"
        $rc = 1
    }
    Write-Host '::endgroup::'
    if ($rc -ne 0) {
        Write-Host "[FAIL] $Name (exit $rc)"
        [void]$failures.Add($Name)
        return $false
    }
    Write-Host "[PASS] $Name"
    return $true
}

$ok = Invoke-Phase 'Ports free before launch' { & (Join-Path $here 'assert_ports_free.ps1') }

# The launcher runs exactly as the desktop shortcut starts it (no GR_CI; docker shim; browser recorder).
if ($ok) { $ok = Invoke-Phase 'Launch via desktop shortcut' { & (Join-Path $here 'launch_shortcut.ps1') -Tag '1' } }

if ($ok) { $ok = Invoke-Phase 'Start services' { & (Join-Path $here 'start_services.ps1') -Root $Root } }

if ($ok) {
    $ok = Invoke-Phase 'Browser opened once, after the success line (G3)' {
        $open = Join-Path $art 'open.log'
        $stop = (Get-Date).AddSeconds(120)
        while (-not (Test-Path $open) -and (Get-Date) -lt $stop) { Start-Sleep -Seconds 3 }
        $lines = @(Get-Content $open -ErrorAction SilentlyContinue | Where-Object { $_.Trim() })
        if ($lines.Count -ne 1 -or $lines[0].Trim() -ne 'http://localhost:3001') { throw "open.log: $($lines -join ' | ')" }
        $out = @(Get-Content (Join-Path $logs 'bat.out') -Encoding UTF8)
        $i = [Array]::FindIndex([string[]]$out, [Predicate[string]]{ param($l) $l.StartsWith('[OPEN] ') })
        if ($i -lt 1 -or -not $out[$i - 1].StartsWith('[SUCCESS]')) { throw "[OPEN] marker not right after the success line (index $i)" }
        Write-Host "[OK] browser recorder: $($lines[0]) after: $($out[$i - 1])"
    }
}

if ($ok) {
    $ok = Invoke-Phase 'Services alive' {
        $dead = 0
        foreach ($n in 'bat', 'node-server', 'collector') {
            $f = Join-Path $logs "$n.pid"
            if (Test-Path $f) {
                $id = [int](Get-Content $f -Raw).Trim()
                $p = Get-Process -Id $id -ErrorAction SilentlyContinue
                if ($p) { Write-Host "[OK] $n pid $id alive ($($p.ProcessName))" }
                else { Write-Host "[DEAD] $n pid $id"; if ($n -ne 'bat') { $dead++ } }
            }
        }
        Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue |
            Where-Object { $_.LocalPort -in 3001, 8000, 8001, 8003, 8004, 8888 } |
            Sort-Object LocalPort | Format-Table LocalAddress, LocalPort, OwningProcess -AutoSize | Out-String | Write-Host
        if ($dead -gt 0) { throw 'a service process is not alive' }
    }
}

if ($ok) {
    $ok = Invoke-Phase 'E2E (Japanese upload + grounded chat)' {
        & node scripts/ci/e2e_japanese.mjs --base http://127.0.0.1:3001 --warm-requests 8 --deadline-s 120 --out e2e.json
    }
}

if ($ok) {
    $ok = Invoke-Phase 'Assert native OCR path (no asPDF fallback)' {
        $files = Get-ChildItem $logs -Filter 'collector.*' -ErrorAction SilentlyContinue
        $txt = ($files | ForEach-Object { Get-Content $_.FullName -Raw -ErrorAction SilentlyContinue }) -join "`n"
        if ($txt -match 'MarkItDown \+ Tesseract OCR pipeline failed' -or $txt -match 'Falling back') {
            throw 'asPDF fell back from the MarkItDown OCR pipeline'
        }
        if ($txt -notmatch 'Attempting conversion via MarkItDown') {
            throw 'collector log lacks the MarkItDown conversion attempt'
        }
    }
}

if ($ok) {
    $ok = Invoke-Phase 'Capture reranker metadata' {
        $h = Invoke-RestMethod -Uri 'http://127.0.0.1:8001/health' -TimeoutSec 30
        $cfg = Get-Content (Join-Path $Root 'config\app_config.json') -Raw | ConvertFrom-Json
        $meta = [ordered]@{
            tier            = $h.tier
            device          = $h.device
            precision       = $h.precision
            batch_size      = $h.batch_size
            candidate_count = $h.candidate_count
            timeout_ms      = $cfg.reranker.timeout_ms
        }
        $meta | ConvertTo-Json | Set-Content -Encoding utf8 rerank_meta.json
        Get-Content rerank_meta.json
    }
}

if ($ok) {
    [void](Invoke-Phase 'Measure memory / rerank latency' {
        $py = Join-Path $Root '.venv\Scripts\python.exe'
        $nodeLog = Join-Path $logs 'node-server.out'
        & $py scripts/measure_memory_footprint.py --label new --node-log $nodeLog --duration 1200 --wait-unload-max 1500 --out docs/eval/16-WINDOWS-CPU-E2E.md
    })
}

# 17-04: native persistence + X-close. Seed after the E2E, then hard-kill the launcher, restart the DB
# owner, relaunch through the shortcut and verify (all inside xclose_and_restart.ps1).
if ($ok) {
    $ok = Invoke-Phase 'Persistence seed' {
        & node scripts/ci/persistence_check.mjs --phase seed --state (Join-Path $art 'persistence_state.json') --base http://127.0.0.1:3001
    }
}
if ($ok) {
    $ok = Invoke-Phase 'X-close teardown, node restart, relaunch, persistence verify (G4/G5)' {
        & (Join-Path $here 'xclose_and_restart.ps1') -Root $Root
    }
}

# Always tear down (stop flag -> bat exit -> ports free assertion), even after failures.
$shimBefore = 0
$shimLog = Join-Path $art 'docker-shim-stack.log'
if (Test-Path $shimLog) { $shimBefore = @(Get-Content $shimLog | Where-Object { $_ -like "$gr|compose down*" }).Count }
$tornDown = Invoke-Phase 'Teardown and assert ports free' { & (Join-Path $here 'stop_and_assert.ps1') -Root $Root }

# Keypress path (stop.flag stands in for Enter): the bat itself runs compose down and writes
# shutdown.done, so the watchdog exits with shutdown-done and no second teardown.
if ($ok -and $tornDown) {
    [void](Invoke-Phase 'Keypress path: compose down + watchdog shutdown-done' {
        $wd = Join-Path $logs 'watchdog.log'
        $stop = (Get-Date).AddSeconds(30)
        $last = ''
        while ((Get-Date) -lt $stop) {
            $last = (@(Get-Content $wd -ErrorAction SilentlyContinue) | Select-Object -Last 1)
            if ($last -match 'shutdown-done') { break }
            Start-Sleep -Seconds 2
        }
        Copy-Item $wd $art -Force -ErrorAction SilentlyContinue
        $downs = @(Get-Content $shimLog | Where-Object { $_ -like "$gr|compose down*" }).Count
        if ($downs -le $shimBefore) { throw "no compose down recorded by the keypress teardown ($downs)" }
        if ($last -notmatch 'shutdown-done') { throw "watchdog did not exit with shutdown-done (last: $last)" }
        Write-Host "[OK] keypress teardown: compose down recorded, watchdog: $last"
    })
}

if ($failures.Count -gt 0) {
    Write-Host "[SUMMARY] failed phases: $($failures -join '; ')"
    ($failures -join '; ') | Set-Content -Encoding utf8 stack_failures.txt
    exit 1
}
Write-Host '[SUMMARY] all phases passed'
exit 0
