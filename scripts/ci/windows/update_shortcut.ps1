# CI-only: runs the "Update GeoRhizome AI.lnk" target exactly as a user would, but the updater downloads
# a zip of the branch checkout via GR_UPDATE_ZIP_URL (never main), with the docker shim on PATH.
# Before: the installed compose/bat are made stale (an old install with restart unless-stopped).
# After: their CRLF/BOM-normalised SHA256 must equal the branch files (installer writes CRLF, no BOM).
param([string]$Repo = (Split-Path -Parent (Split-Path -Parent (Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)))))
$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$gr = Join-Path $env:USERPROFILE '.georhizome'
$art = Join-Path $env:RUNNER_TEMP 'lifecycle-artifacts'
New-Item -ItemType Directory -Force -Path $art | Out-Null
$empty = Join-Path $art "empty-update_shortcut-$([guid]::NewGuid().ToString("N")).in"
New-Item -ItemType File -Force -Path $empty | Out-Null

function Get-NormHash([string]$Path) {
    $b = [System.IO.File]::ReadAllBytes($Path)
    if ($b.Length -ge 3 -and $b[0] -eq 0xEF -and $b[1] -eq 0xBB -and $b[2] -eq 0xBF) { $b = $b[3..($b.Length - 1)] }
    $text = [System.Text.Encoding]::UTF8.GetString($b).Replace("`r`n", "`n")
    $sha = [System.Security.Cryptography.SHA256]::Create()
    return ([System.BitConverter]::ToString($sha.ComputeHash([System.Text.Encoding]::UTF8.GetBytes($text)))).Replace('-', '')
}

Remove-Item Env:GR_CI -ErrorAction SilentlyContinue
$log = Join-Path $art 'docker-shim-update.log'
Remove-Item -Force -ErrorAction SilentlyContinue $log
& (Join-Path $here 'docker_shim.ps1') -Mode running -Log $log

$zip = Join-Path $env:RUNNER_TEMP 'branch.zip'
Remove-Item -Force -ErrorAction SilentlyContinue $zip
Push-Location $Repo
& git archive --format=zip --prefix=GeoRhizome_AI-LTS/ -o $zip HEAD
$rc = $LASTEXITCODE
Pop-Location
if ($rc -ne 0) { throw "git archive failed ($rc)" }
$env:GR_UPDATE_ZIP_URL = $zip

# Simulate an old install so the refresh is observable.
$compose = Join-Path $gr 'docker-compose.yml'
$bat = Join-Path $gr 'start_georhizome.bat'
(Get-Content $compose -Raw).Replace('restart: "no"', 'restart: unless-stopped') | Set-Content -NoNewline -Encoding ascii $compose
Add-Content -Path $bat -Value 'rem stale launcher from an older install'

$lnk = Join-Path ([Environment]::GetFolderPath('Desktop')) 'Update GeoRhizome AI.lnk'
$s = (New-Object -ComObject WScript.Shell).CreateShortcut($lnk)
$out = Join-Path $art 'update.out'
$err = Join-Path $art 'update.err'
$p = Start-Process -FilePath 'cmd.exe' -ArgumentList ('/c "' + $s.TargetPath + '"') -WorkingDirectory $s.WorkingDirectory `
    -Wait -PassThru -NoNewWindow -RedirectStandardInput $empty -RedirectStandardOutput $out -RedirectStandardError $err
$text = ((Get-Content $out -Encoding UTF8 -ErrorAction SilentlyContinue) + (Get-Content $err -Encoding UTF8 -ErrorAction SilentlyContinue)) -join "`n"
Write-Host $text
$fail = @()
if ($p.ExitCode -ne 0) { $fail += "update exit $($p.ExitCode)" }
if ($text.Contains('[ERROR]')) { $fail += 'updater printed [ERROR]' }
if (-not $text.Contains('[SUCCESS]')) { $fail += 'updater did not print [SUCCESS]' }
$shim = if (Test-Path $log) { Get-Content $log } else { @() }
if (-not @($shim | Where-Object { $_ -like "$gr|compose pull*" }).Count) { $fail += "shim log lacks compose pull in $gr" }
$pairs = @(
    @($bat, (Join-Path $Repo 'installers\start_georhizome.bat')),
    @($compose, (Join-Path $Repo 'installers\georhizome-compose.yml'))
)
foreach ($pair in $pairs) {
    $a = Get-NormHash $pair[0]
    $b = Get-NormHash $pair[1]
    Write-Host "SHA256(norm) $($pair[0]) = $a ; branch $($pair[1]) = $b"
    if ($a -ne $b) { $fail += "$($pair[0]) differs from branch file" }
}
[ordered]@{ ok = ($fail.Count -eq 0); exit = $p.ExitCode; failures = $fail } | ConvertTo-Json | Set-Content -Encoding utf8 (Join-Path $art 'update-shortcut.json')
if ($fail.Count -gt 0) { Write-Host "[FAIL] $($fail -join '; ')"; exit 1 }
Write-Host '[OK] update shortcut refreshed bat + compose from the branch zip'
exit 0
