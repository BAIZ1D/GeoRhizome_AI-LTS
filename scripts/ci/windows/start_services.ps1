# INSTALLED COPY ONLY (-Root), never the git checkout.
# Starts the native node server :3001 (DB owner) and collector :8888 (D-04) and waits for every service.
# The launcher bat (model services :8000-:8004, watchdog, shim compose up) is started separately through
# the desktop shortcut target by launch_shortcut.ps1 (17-04).
#   (default)  start node server + collector, wait for model services and node
#   -NodeOnly  start node server + collector, wait for node only (restart_node.ps1)
#   -ReadyOnly start nothing, wait for model services and node (after a relaunch)
param(
    [Parameter(Mandatory=$true)][string]$Root,
    [switch]$NodeOnly,
    [switch]$ReadyOnly
)
$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$gr = Join-Path $env:USERPROFILE '.georhizome'
$logs = Join-Path $gr 'logs'
New-Item -ItemType Directory -Force -Path $logs | Out-Null

$env:PYTHONIOENCODING = 'utf-8'
$env:PYTHON_PATH = Join-Path $Root '.venv\Scripts\python.exe'
$env:NODE_ENV = 'production'
$env:STORAGE_DIR = Join-Path $Root 'georhizome-ai-source\server\storage'
# TESSDATA_PREFIX comes from install.ps1 (~/.georhizome/tessdata holds jpn/jpn_vert); never point
# it at Program Files\Tesseract-OCR\tessdata, which has no Japanese models (run 6-12 OCR failure).

$empty = Join-Path $logs "empty-start_services-$([guid]::NewGuid().ToString("N")).in"
New-Item -ItemType File -Force -Path $empty | Out-Null

function Start-Logged([string]$Exe, [string]$ArgList, [string]$Cwd, [string]$Name) {
    return Start-Process -FilePath $Exe -ArgumentList $ArgList -WorkingDirectory $Cwd -PassThru -NoNewWindow `
        -RedirectStandardInput $empty `
        -RedirectStandardOutput (Join-Path $logs "$Name.out") `
        -RedirectStandardError (Join-Path $logs "$Name.err")
}
function Show-Tail([string]$Name) {
    foreach ($ext in @('out', 'err', 'log')) {
        $f = Join-Path $logs "$Name.$ext"
        if (Test-Path $f) { Write-Host "--- tail $f"; Get-Content -Tail 40 $f }
    }
}
function Wait-Ready([string]$Name, [string]$Url, [int]$Deadline, [string]$LogName) {
    $stop = (Get-Date).AddSeconds($Deadline)
    while ((Get-Date) -lt $stop) {
        try {
            $r = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 5
            if ($r.StatusCode -eq 200) { Write-Host "[OK] $Name ready ($Url)"; return }
        } catch { }
        Start-Sleep -Seconds 5
    }
    Write-Host "[FAIL] $Name not ready within $Deadline s ($Url)"
    Show-Tail $LogName
    exit 1
}
function Start-NodeServices {
    $src = Join-Path $Root 'georhizome-ai-source'
    # Fresh logs per start; keep the previous run's output for the artifacts.
    foreach ($n in 'node-server', 'collector') {
        foreach ($ext in 'out', 'err') {
            $f = Join-Path $logs "$n.$ext"
            if (Test-Path $f) { Copy-Item $f (Join-Path $logs ("$n.prev-{0}.$ext" -f (Get-Date -Format 'HHmmss'))) -Force }
        }
    }
    $srv = Start-Logged 'node' 'index.js' (Join-Path $src 'server') 'node-server'
    $srv.Id | Out-File -Encoding ascii (Join-Path $logs 'node-server.pid')
    $col = Start-Logged 'node' 'index.js' (Join-Path $src 'collector') 'collector'
    $col.Id | Out-File -Encoding ascii (Join-Path $logs 'collector.pid')
}
function Wait-ModelServices {
    Wait-Ready 'embedder' 'http://127.0.0.1:8000/health' 300 'bge'
    Wait-Ready 'reranker' 'http://127.0.0.1:8001/health' 300 'reranker'
    Wait-Ready 'sparse' 'http://127.0.0.1:8004/health' 300 'sparse'
    Wait-Ready 'chat' 'http://127.0.0.1:8003/v1/models' 600 'chat'
}
function Wait-NodeServices {
    Wait-Ready 'node server' 'http://127.0.0.1:3001/api/ping' 300 'node-server'
    Wait-Ready 'collector' 'http://127.0.0.1:8888/' 300 'collector'
}

if ($NodeOnly) {
    Start-NodeServices
    Wait-NodeServices
    exit 0
}
if (-not $ReadyOnly) {
    # The launcher keeps an existing server\.env (write-env); make sure the native rewrite is applied.
    & (Join-Path $here 'apply_native_env.ps1') -Root $Root
    if ($LASTEXITCODE -ne 0) { exit 1 }
    Start-NodeServices
}
Wait-ModelServices
Wait-NodeServices
Write-Host "[OK] all services ready"
exit 0
