# CI-only fake docker (never shipped). -Mode absent removes every real docker dir from PATH of THIS
# process; other modes prepend a docker.exe recorder: each call appends "<cwd>|args" to GR_FAKE_DOCKER_LOG.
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

# The shim must be a real .exe: start_georhizome.bat calls `docker compose up` without `call`, and a
# .cmd shim would transfer control and silently end the launcher (17-08 run 47017894279). Real
# docker.exe returns, so an .exe shim keeps the launcher's control flow identical to production.
$exe = Join-Path $Dir 'docker.exe'
if (-not (Test-Path $exe)) {
    $src = @'
using System;
using System.IO;
public static class FakeDocker {
    public static int Main(string[] args) {
        string line = Environment.CurrentDirectory + "|" + string.Join(" ", args);
        string log = Environment.GetEnvironmentVariable("GR_FAKE_DOCKER_LOG");
        if (!String.IsNullOrEmpty(log)) { File.AppendAllText(log, line + "\r\n"); }
        string mode = Environment.GetEnvironmentVariable("GR_FAKE_DOCKER_MODE");
        bool isInfo = args.Length > 0 ? String.Equals(args[0], "info", StringComparison.OrdinalIgnoreCase) : false;
        bool isDown = String.Equals(mode, "down", StringComparison.OrdinalIgnoreCase);
        if (isInfo) { if (isDown) { return 1; } }
        return 0;
    }
}
'@
    Add-Type -TypeDefinition $src -Language CSharp -OutputAssembly $exe -OutputType ConsoleApplication
}
Remove-Item -Force -ErrorAction SilentlyContinue (Join-Path $Dir 'docker.cmd')

$env:GR_FAKE_DOCKER_LOG = $Log
$env:GR_FAKE_DOCKER_MODE = $Mode
if ($Mode -eq 'absent') {
    $env:PATH = $kept -join ';'
    if (Get-Command docker -ErrorAction SilentlyContinue) { throw "docker still resolvable in absent mode: $((Get-Command docker).Source)" }
    Write-Host '[OK] docker absent from PATH'
} else {
    # Shim goes first; real docker dirs are NOT dropped here because on the hosted runner docker.exe
    # lives in C:\Windows\System32, and dropping it hid robocopy/cmd from install.ps1 (17-08 run 47014945053).
    $all = @($env:PATH -split ';' | Where-Object { $_ -and ($_.TrimEnd('\') -ne $Dir.TrimEnd('\')) })
    $env:PATH = (@($Dir) + $all) -join ';'
    $src = (Get-Command docker -ErrorAction Stop).Source
    if ($src -ne $exe) { throw "docker resolves to $src, not the shim" }
    Write-Host "[OK] docker -> shim ($Mode): $src"
}
