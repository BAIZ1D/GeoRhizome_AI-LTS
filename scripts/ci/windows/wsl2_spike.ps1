# Informational WSL2 spike (D-03): can the Linux georhizome-core container run on a hosted Windows runner?
# Every stage is try/catch; results go to wsl2-spike.json as {stage: {status: ok|fail|skipped, detail}}.
# Never gates anything: always exits 0. No tokens; the GHCR image is public.
param([string]$Out = (Join-Path $env:GITHUB_WORKSPACE 'wsl2-spike.json'))
$ErrorActionPreference = 'Continue'
$repo = Split-Path -Parent (Split-Path -Parent (Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)))
$results = [ordered]@{}
$distro = 'Ubuntu'

function Set-Stage([string]$Name, [string]$Status, [string]$Detail) {
    $d = if ($Detail.Length -gt 3000) { $Detail.Substring($Detail.Length - 3000) } else { $Detail }
    $results[$Name] = [ordered]@{ status = $Status; detail = $d }
    Write-Host "[$Status] $Name"
    Write-Host $d
}
function Invoke-Stage([string]$Name, [string[]]$Needs, [scriptblock]$Body) {
    foreach ($n in $Needs) {
        if (-not $results.Contains($n) -or $results[$n].status -ne 'ok') { Set-Stage $Name 'skipped' "needs $n"; return }
    }
    $global:LASTEXITCODE = 0
    try {
        $o = (& $Body 2>&1 | Out-String)
        if ($LASTEXITCODE -ne 0) { Set-Stage $Name 'fail' "exit $LASTEXITCODE`n$o" } else { Set-Stage $Name 'ok' $o }
    } catch {
        Set-Stage $Name 'fail' $_.Exception.Message
    }
}
function Invoke-Wsl([string]$Cmd) { & wsl.exe -d $distro -u root -e sh -c $Cmd }

# Image named in the shipped compose template (not retyped here).
$image = ([regex]::Match((Get-Content (Join-Path $repo 'installers\georhizome-compose.yml') -Raw), 'image:\s*(\S+)')).Groups[1].Value

Invoke-Stage 'wsl_install' @() {
    & wsl.exe --install -d $distro --no-launch
    & wsl.exe --set-default-version 2
    $global:LASTEXITCODE = 0
    & wsl.exe -d $distro -u root -e uname -a
}
Invoke-Stage 'dockerd_start' @('wsl_install') {
    Invoke-Wsl "export DEBIAN_FRONTEND=noninteractive; apt-get update -qq && apt-get install -y -qq docker.io curl >/dev/null && (nohup dockerd >/var/log/dockerd.log 2>&1 &) && sleep 15 && docker info --format '{{.ServerVersion}}'"
}
Invoke-Stage 'image_pull' @('dockerd_start') { Invoke-Wsl "docker pull $image" }
Invoke-Stage 'container_up' @('image_pull') {
    Invoke-Wsl "docker run -d --name georhizome-core -p 3001:3001 $image && sleep 60 && docker ps --filter name=georhizome-core"
}
Invoke-Stage 'windows_to_container_3001' @('container_up') {
    $r = Invoke-WebRequest -Uri 'http://127.0.0.1:3001/api/ping' -UseBasicParsing -TimeoutSec 30
    "HTTP $($r.StatusCode) $($r.Content)"
}
Invoke-Stage 'container_to_windows_host' @('container_up') {
    # Stand-in for a host model port: a Windows-side listener on 8002, reached from a container by
    # host.docker.internal mapped to the WSL default gateway (the Windows host on NAT networking).
    $srv = Start-Process -FilePath 'python' -ArgumentList '-m', 'http.server', '8002', '--bind', '0.0.0.0' -PassThru -WindowStyle Hidden
    Start-Sleep -Seconds 5
    try {
        Invoke-Wsl "GW=`$(ip route | awk '/default/ {print `$3; exit}'); echo gateway=`$GW; docker run --rm --add-host host.docker.internal:`$GW curlimages/curl:8.10.1 -fsS -m 10 -o /dev/null -w '%{http_code}' http://host.docker.internal:8002/"
    } finally {
        Stop-Process -Id $srv.Id -Force -ErrorAction SilentlyContinue
    }
}

$results | ConvertTo-Json -Depth 4 | Set-Content -Encoding utf8 $Out
Write-Host "[INFO] wrote $Out"
exit 0
