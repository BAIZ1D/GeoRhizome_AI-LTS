# INSTALLED COPY ONLY (-Root), never the git checkout.
# Starts the real start_georhizome.bat (GR_CI=1) plus native node server and collector (D-04).
param([Parameter(Mandatory=$true)][string]$Root)
$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$gr = Join-Path $env:USERPROFILE '.georhizome'
$logs = Join-Path $gr 'logs'
New-Item -ItemType Directory -Force -Path $logs | Out-Null
& (Join-Path $here 'assert_ports_free.ps1')
if ($LASTEXITCODE -ne 0) { exit 1 }

$env:GR_CI = '1'
$env:PYTHONIOENCODING = 'utf-8'
$env:PYTHON_PATH = Join-Path $Root '.venv\Scripts\python.exe'
$env:NODE_ENV = 'production'
$env:STORAGE_DIR = Join-Path $Root 'georhizome-ai-source\server\storage'
# TESSDATA_PREFIX comes from install.ps1 (~/.georhizome/tessdata holds jpn/jpn_vert); never point
# it at Program Files\Tesseract-OCR\tessdata, which has no Japanese models (run 6-12 OCR failure).
Remove-Item -Force -ErrorAction SilentlyContinue (Join-Path $gr 'stop.flag')

$empty = Join-Path $logs 'empty.in'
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

$startTime = Get-Date
$bat = Start-Logged 'cmd.exe' ('/c "' + (Join-Path $gr 'start_georhizome.bat') + '"') $gr 'bat'
$bat.Id | Out-File -Encoding ascii (Join-Path $logs 'bat.pid')

# The bat regenerates server\.env (write-env, host.docker.internal) at its start; wait for that, then rewrite.
$envFile = Join-Path $Root 'georhizome-ai-source\server\.env'
$stop = (Get-Date).AddSeconds(90)
while ((Get-Date) -lt $stop) {
    if ((Test-Path $envFile) -and ((Get-Item $envFile).LastWriteTime -ge $startTime.AddSeconds(-1))) { break }
    Start-Sleep -Seconds 2
}
& (Join-Path $here 'apply_native_env.ps1') -Root $Root
if ($LASTEXITCODE -ne 0) { exit 1 }

$src = Join-Path $Root 'georhizome-ai-source'
$srv = Start-Logged 'node' 'index.js' (Join-Path $src 'server') 'node-server'
$srv.Id | Out-File -Encoding ascii (Join-Path $logs 'node-server.pid')
$col = Start-Logged 'node' 'index.js' (Join-Path $src 'collector') 'collector'
$col.Id | Out-File -Encoding ascii (Join-Path $logs 'collector.pid')

Wait-Ready 'embedder' 'http://127.0.0.1:8000/health' 300 'bge'
Wait-Ready 'reranker' 'http://127.0.0.1:8001/health' 300 'reranker'
Wait-Ready 'sparse' 'http://127.0.0.1:8004/health' 300 'sparse'
Wait-Ready 'chat' 'http://127.0.0.1:8003/v1/models' 600 'chat'
Wait-Ready 'node server' 'http://127.0.0.1:3001/api/ping' 300 'node-server'
Wait-Ready 'collector' 'http://127.0.0.1:8888/' 300 'collector'
Write-Host "[OK] all services ready"
exit 0
