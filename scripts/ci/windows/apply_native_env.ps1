# INSTALLED COPY ONLY (-Root), never the git checkout.
# Native-dev recipe (D-04): rewrite container->host URLs to 127.0.0.1 in the installed server\.env
# and config\app_config.json. Never use 'localhost' (Node 18 resolves ::1 first; spike probe 1).
# Runner-only; the workflow never runs git add afterwards (T-16-18).
param([Parameter(Mandatory=$true)][string]$Root)
$ErrorActionPreference = 'Stop'
if ($env:GITHUB_WORKSPACE) {
    $r = [IO.Path]::GetFullPath($Root).TrimEnd('\')
    $w = [IO.Path]::GetFullPath($env:GITHUB_WORKSPACE).TrimEnd('\')
    if ($r -eq $w -or $w.StartsWith($r + '\')) { Write-Host "[FAIL] -Root equals/contains GITHUB_WORKSPACE; refusing"; exit 1 }
}
$utf8 = New-Object System.Text.UTF8Encoding($false)
$envFile = Join-Path $Root 'georhizome-ai-source\server\.env'
if (-not (Test-Path $envFile)) { Write-Host "[FAIL] missing $envFile"; exit 1 }
$keys = @('GENERIC_OPEN_AI_BASE_PATH', 'EMBEDDING_BASE_PATH', 'HARDWARE_SERVER_URL', 'SPARSE_BASE_PATH')
$lines = [IO.File]::ReadAllLines($envFile, $utf8)
$out = @()
foreach ($line in $lines) {
    foreach ($k in $keys) {
        if ($line -match ('^\s*' + $k + '\s*=') -and $line.Contains('host.docker.internal')) {
            $line = $line.Replace('host.docker.internal', '127.0.0.1')
            Write-Host "[INFO] .env $k -> 127.0.0.1"
        }
    }
    $out += $line
}
[IO.File]::WriteAllText($envFile, (($out -join "`n") + "`n"), $utf8)

$cfgFile = Join-Path $Root 'config\app_config.json'
if (-not (Test-Path $cfgFile)) { Write-Host "[FAIL] missing $cfgFile"; exit 1 }
$cfg = [IO.File]::ReadAllText($cfgFile, $utf8) | ConvertFrom-Json
$cfg.reranker.base_url = 'http://127.0.0.1:8001/rerank'
[IO.File]::WriteAllText($cfgFile, ($cfg | ConvertTo-Json -Depth 20), $utf8)
Write-Host "[INFO] app_config.json reranker.base_url -> http://127.0.0.1:8001/rerank"
exit 0
