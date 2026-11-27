# Runs start -> E2E -> OCR assertion -> reranker metadata -> measurement -> teardown inside ONE
# workflow step. The Actions runner kills every process started by a step when that step ends
# (observed in run 4: bat, node, collector and all python services were dead one step later),
# so the whole stack lifecycle must live in a single step. Teardown always runs last.
# Run from the repository workspace root; services run from the installed copy (-Root).
param([Parameter(Mandatory=$true)][string]$Root)
$ErrorActionPreference = 'Continue'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$logs = Join-Path $env:USERPROFILE '.georhizome\logs'
$failures = New-Object System.Collections.ArrayList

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

$ok = Invoke-Phase 'Start services' { & (Join-Path $here 'start_services.ps1') -Root $Root }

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

# Always tear down (stop flag -> bat exit -> ports free assertion), even after failures.
[void](Invoke-Phase 'Teardown and assert ports free' { & (Join-Path $here 'stop_and_assert.ps1') -Root $Root })

if ($failures.Count -gt 0) {
    Write-Host "[SUMMARY] failed phases: $($failures -join '; ')"
    ($failures -join '; ') | Set-Content -Encoding utf8 stack_failures.txt
    exit 1
}
Write-Host '[SUMMARY] all phases passed'
exit 0
