# Provision native Node deps in the INSTALLED COPY ONLY (-Root), never the git checkout (D-04).
param([Parameter(Mandatory=$true)][string]$Root)
$ErrorActionPreference = 'Stop'
$env:PUPPETEER_SKIP_DOWNLOAD = 'true'
$env:CHECKPOINT_DISABLE = '1'
if ($env:GITHUB_WORKSPACE) {
    $r = [IO.Path]::GetFullPath($Root).TrimEnd('\')
    $w = [IO.Path]::GetFullPath($env:GITHUB_WORKSPACE).TrimEnd('\')
    if ($r -eq $w -or $w.StartsWith($r + '\')) { Write-Host "[FAIL] -Root must not be/contain GITHUB_WORKSPACE"; exit 1 }
}
function Invoke-Step([string]$Name, [scriptblock]$Cmd) {
    Write-Host "[INFO] $Name"
    & $Cmd
    if ($LASTEXITCODE -ne 0) { Write-Host "[FAIL] $Name (exit $LASTEXITCODE)"; exit 1 }
}
$src = Join-Path $Root 'georhizome-ai-source'
foreach ($d in @('server', 'collector')) {
    Push-Location (Join-Path $src $d)
    Invoke-Step "yarn install ($d)" { yarn install --frozen-lockfile }
    Pop-Location
}
Push-Location (Join-Path $src 'server')
Invoke-Step 'prisma generate' { npx prisma generate --schema=./prisma/schema.prisma }
Invoke-Step 'prisma migrate deploy' { npx prisma migrate deploy --schema=./prisma/schema.prisma }
Pop-Location
Write-Host "[OK] node setup complete"
exit 0
