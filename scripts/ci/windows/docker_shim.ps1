# CI-only fake docker (never shipped). Removes every real docker from PATH of THIS process and, unless
# -Mode absent, prepends a docker.cmd recorder: each call appends "%CD%|args" to GR_FAKE_DOCKER_LOG.
# GR_FAKE_DOCKER_MODE=down makes `docker info` exit 1 (Docker Desktop installed but not running).
param(
    [ValidateSet('absent', 'down', 'running')][string]$Mode = 'running',
    [string]$Dir = (Join-Path $env:RUNNER_TEMP 'docker-shim'),
    [string]$Log = (Join-Path $env:RUNNER_TEMP 'lifecycle-artifacts\docker-shim.log')
)
$ErrorActionPreference = 'Stop'
New-Item -ItemType Directory -Force -Path $Dir, (Split-Path -Parent $Log) | Out-Null

# Drop every PATH entry that resolves a real docker (Pitfall 3).
$realDirs = @(Get-Command docker -All -ErrorAction SilentlyContinue |
    Where-Object { $_.Source -and ((Split-Path -Parent $_.Source) -ne $Dir) } |
    ForEach-Object { (Split-Path -Parent $_.Source).TrimEnd('\') })
$kept = @($env:PATH -split ';' | Where-Object { $_ -and ($realDirs -notcontains $_.TrimEnd('\')) -and ($_.TrimEnd('\') -ne $Dir.TrimEnd('\')) })

$cmd = @(
    '@echo off',
    '>>"%GR_FAKE_DOCKER_LOG%" echo %CD%^|%*',
    'if /i "%~1"=="info" if /i "%GR_FAKE_DOCKER_MODE%"=="down" exit /b 1',
    'exit /b 0'
) -join "`r`n"
[System.IO.File]::WriteAllText((Join-Path $Dir 'docker.cmd'), $cmd + "`r`n", [System.Text.Encoding]::ASCII)

$env:GR_FAKE_DOCKER_LOG = $Log
$env:GR_FAKE_DOCKER_MODE = $Mode
if ($Mode -eq 'absent') {
    $env:PATH = $kept -join ';'
    if (Get-Command docker -ErrorAction SilentlyContinue) { throw "docker still resolvable in absent mode: $((Get-Command docker).Source)" }
    Write-Host '[OK] docker absent from PATH'
} else {
    $env:PATH = (@($Dir) + $kept) -join ';'
    $src = (Get-Command docker -ErrorAction Stop).Source
    if ($src -ne (Join-Path $Dir 'docker.cmd')) { throw "docker resolves to $src, not the shim" }
    Write-Host "[OK] docker -> shim ($Mode): $src"
}
