# CI-only: start the launcher exactly as the "GeoRhizome AI.lnk" desktop shortcut does (TargetPath +
# WorkingDirectory read back via WScript.Shell), without GR_CI, with the narrow seams:
#   GR_UNATTENDED=1 (no pause), GR_STOP_FLAG=1 (stop.flag teardown), GR_OPEN_CMD = browser recorder,
#   docker shim on PATH (compose up / exec / down are recorded, the runner has no Linux engine).
# Writes logs\bat.pid (the launcher cmd.exe PID) and prints it.
param([string]$Tag = '1')
$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$gr = Join-Path $env:USERPROFILE '.georhizome'
$logs = Join-Path $gr 'logs'
$art = Join-Path $env:RUNNER_TEMP 'lifecycle-artifacts'
New-Item -ItemType Directory -Force -Path $logs, $art | Out-Null
$empty = Join-Path $logs "empty-launch_shortcut-$([guid]::NewGuid().ToString("N")).in"
New-Item -ItemType File -Force -Path $empty | Out-Null

& (Join-Path $here 'docker_shim.ps1') -Mode running -Log (Join-Path $art 'docker-shim-stack.log')
Remove-Item Env:GR_CI -ErrorAction SilentlyContinue
$env:GR_UNATTENDED = '1'
$env:GR_STOP_FLAG = '1'
$env:GR_OPEN_CMD = Join-Path $here 'open_recorder.cmd'
$env:GR_OPEN_LOG = Join-Path $art 'open.log'
$env:PYTHONIOENCODING = 'utf-8'
Remove-Item -Force -ErrorAction SilentlyContinue (Join-Path $gr 'stop.flag')

$lnk = Join-Path ([Environment]::GetFolderPath('Desktop')) 'GeoRhizome AI.lnk'
if (-not (Test-Path $lnk)) { throw "missing shortcut $lnk" }
$s = (New-Object -ComObject WScript.Shell).CreateShortcut($lnk)
$name = if ($Tag -eq '1') { 'bat' } else { "bat-$Tag" }
$p = Start-Process -FilePath 'cmd.exe' -ArgumentList ('/c "' + $s.TargetPath + '"') -WorkingDirectory $s.WorkingDirectory `
    -PassThru -NoNewWindow -RedirectStandardInput $empty `
    -RedirectStandardOutput (Join-Path $logs "$name.out") -RedirectStandardError (Join-Path $logs "$name.err")
$p.Id | Out-File -Encoding ascii (Join-Path $logs 'bat.pid')
Write-Host "[OK] launched $($s.TargetPath) via shortcut (cwd $($s.WorkingDirectory)), launcher pid $($p.Id), log $name.out"
exit 0
