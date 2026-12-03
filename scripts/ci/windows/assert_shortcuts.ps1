# Reads back both desktop shortcuts created by install.ps1 (WScript.Shell CreateShortcut loads existing .lnk).
$ErrorActionPreference = 'Stop'
$gr = Join-Path $env:USERPROFILE '.georhizome'
$desktop = [Environment]::GetFolderPath('Desktop')
if ([string]::IsNullOrEmpty($desktop)) { throw 'Desktop folder path is empty' }
$shell = New-Object -ComObject WScript.Shell
$expect = @{
    'GeoRhizome AI.lnk'        = (Join-Path $gr 'start_georhizome.bat')
    'Update GeoRhizome AI.lnk' = (Join-Path $gr 'update_georhizome.bat')
}
foreach ($name in $expect.Keys) {
    $path = Join-Path $desktop $name
    if (-not (Test-Path $path)) { throw "missing shortcut: $path" }
    $s = $shell.CreateShortcut($path)
    if ($s.TargetPath -ne $expect[$name]) { throw "$name TargetPath $($s.TargetPath)" }
    if ($s.WorkingDirectory -ne $gr) { throw "$name WorkingDirectory $($s.WorkingDirectory)" }
    if (-not $s.IconLocation.EndsWith('georhizome.ico,0')) { throw "$name IconLocation $($s.IconLocation)" }
    $ico = $s.IconLocation.Substring(0, $s.IconLocation.Length - 2)
    if (-not (Test-Path $ico)) { throw "$name icon file missing: $ico" }
    if ([string]::IsNullOrEmpty($s.Description)) { throw "$name Description empty" }
    Write-Host "[OK] $name -> $($s.TargetPath) (icon $($s.IconLocation))"
}
exit 0
