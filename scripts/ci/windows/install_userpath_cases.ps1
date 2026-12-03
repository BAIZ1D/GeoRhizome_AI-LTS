# CI-only: runs the REAL install.ps1 user path (no GR_CI) with a fake docker on PATH.
#   absent  -> no docker at all: exit 1 + "not installed" message (step 1, seconds)
#   down    -> docker.exe shim whose `info` exits 1: exit 1 + "not running" message
#   running -> full install; shim log must show `compose pull` run in %USERPROFILE%\.georhizome
# GR_UNATTENDED=1 + stdin from an empty file: ReadKey/pause would hang otherwise (spike #3).
param(
    [Parameter(Mandatory=$true)][string[]]$Cases,
    [string]$Installer = (Join-Path (Split-Path -Parent (Split-Path -Parent (Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)))) 'installers\install.ps1')
)
$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$gr = Join-Path $env:USERPROFILE '.georhizome'
$art = Join-Path $env:RUNNER_TEMP 'lifecycle-artifacts'
New-Item -ItemType Directory -Force -Path $art | Out-Null
$empty = Join-Path $art "empty-install_userpath_cases-$([guid]::NewGuid().ToString("N")).in"
New-Item -ItemType File -Force -Path $empty | Out-Null
# Exact messages from install.ps1 (static test keeps them in sync).
$Expect = @{
    'absent' = 'Docker Desktop がインストールされていません'
    'down'   = 'Docker Desktop が起動していません'
}
Remove-Item Env:GR_CI -ErrorAction SilentlyContinue
$env:GR_UNATTENDED = '1'
$results = [ordered]@{}
$savedPath = $env:PATH
$order = @('absent', 'down', 'running') | Where-Object { $Cases -contains $_ }

foreach ($case in $order) {
    $env:PATH = $savedPath
    $log = Join-Path $art "docker-shim-$case.log"
    Remove-Item -Force -ErrorAction SilentlyContinue $log
    & (Join-Path $here 'docker_shim.ps1') -Mode $case -Log $log
    $out = Join-Path $art "install-$case.out"
    $err = Join-Path $art "install-$case.err"
    $cmd = "[Console]::OutputEncoding=[Text.Encoding]::UTF8; & '$Installer'; exit `$LASTEXITCODE"
    $p = Start-Process -FilePath 'powershell.exe' -ArgumentList @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-Command', $cmd) `
        -Wait -PassThru -NoNewWindow -RedirectStandardInput $empty -RedirectStandardOutput $out -RedirectStandardError $err
    $text = ((Get-Content $out -Encoding UTF8 -ErrorAction SilentlyContinue) + (Get-Content $err -Encoding UTF8 -ErrorAction SilentlyContinue)) -join "`n"
    Write-Host "::group::install.ps1 ($case) exit $($p.ExitCode)"
    Write-Host (($text -split "`n") | Select-Object -Last 60 | Out-String)
    Write-Host '::endgroup::'
    $ok = $true
    $detail = ''
    if ($case -eq 'absent' -or $case -eq 'down') {
        if ($p.ExitCode -ne 1) { $ok = $false; $detail = "exit $($p.ExitCode), expected 1" }
        elseif (-not $text.Contains($Expect[$case])) { $ok = $false; $detail = "message missing: $($Expect[$case])" }
    } else {
        $shim = if (Test-Path $log) { Get-Content $log } else { @() }
        $pull = @($shim | Where-Object { $_ -like "$gr|compose pull*" })
        $info = @($shim | Where-Object { $_ -match '\|info\b' })
        if ($p.ExitCode -ne 0) { $ok = $false; $detail = "exit $($p.ExitCode), expected 0" }
        elseif ($info.Count -lt 1) { $ok = $false; $detail = 'shim log lacks docker info' }
        elseif ($pull.Count -lt 1) { $ok = $false; $detail = "shim log lacks compose pull in $gr" }
        Write-Host "shim log ($case):"; $shim | ForEach-Object { Write-Host "  $_" }
    }
    $results[$case] = [ordered]@{ ok = $ok; exit = $p.ExitCode; detail = $detail }
    Write-Host ("[{0}] case {1} {2}" -f $(if ($ok) { 'PASS' } else { 'FAIL' }), $case, $detail)
}
$env:PATH = $savedPath
$json = Join-Path $art ("userpath-cases-{0}.json" -f ($order -join '-'))
$results | ConvertTo-Json -Depth 4 | Set-Content -Encoding utf8 $json
$bad = @($results.Keys | Where-Object { -not $results[$_].ok })
if ($bad.Count -gt 0) { Write-Host "[FAIL] cases: $($bad -join ', ')"; exit 1 }
exit 0
