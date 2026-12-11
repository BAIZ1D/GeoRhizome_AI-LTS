# GeoRhizome AI - Windows Installer
$Code = @"
using System;
using System.Runtime.InteropServices;
public class ConsoleFont {
    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    public struct CONSOLE_FONT_INFO_EX {
        public uint cbSize;
        public uint nFont;
        public short dwFontSizeX;
        public short dwFontSizeY;
        public int FontFamily;
        public int FontWeight;
        [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 32)]
        public string FaceName;
    }
    [DllImport("kernel32.dll", SetLastError = true)]
    public static extern IntPtr GetStdHandle(int nStdHandle);
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    public static extern bool SetCurrentConsoleFontEx(IntPtr hConsoleOutput, bool bMaximumWindow, ref CONSOLE_FONT_INFO_EX lpConsoleCurrentFontEx);
    public static void SetFont(string fontName) {
        CONSOLE_FONT_INFO_EX info = new CONSOLE_FONT_INFO_EX();
        info.cbSize = (uint)Marshal.SizeOf(info);
        info.FaceName = fontName;
        SetCurrentConsoleFontEx(GetStdHandle(-11), false, ref info);
    }
}
"@
try {
    Add-Type -TypeDefinition $Code -ErrorAction SilentlyContinue
    [ConsoleFont]::SetFont("MS Gothic")
} catch {}

# Default models (LLM, embedder, reranker) come from config\app_config.json via
# installers\georhizome_setup.py; nothing model-specific is hardcoded here.
$ErrorActionPreference = "Stop"
$Utf8NoBom = [System.Text.UTF8Encoding]::new($false)
# CI mode (GR_CI=1) implies every narrow seam below; the Docker check and shortcuts always run.
$CI = [bool]$env:GR_CI
# GR_UNATTENDED=1: no key prompts. GR_SKIP_IMAGE_PULL=1: skip only `docker compose pull`. Unset for users.
$Unattended = ($env:GR_UNATTENDED -eq '1') -or $CI
$SkipImagePull = ($env:GR_SKIP_IMAGE_PULL -eq '1') -or $CI

function Fail([string]$Message) {
    Write-Host "[ERROR] $Message" -ForegroundColor Red
    if (-not $Unattended) {
        Write-Host "Press any key to exit..." -ForegroundColor Cyan
        $null = $Host.UI.RawUI.ReadKey('NoEcho,IncludeKeyDown')
    }
    exit 1
}

# Run a native command and stop with a visible error when it exits non-zero.
function Invoke-Native([string]$Step, [scriptblock]$Command) {
    & $Command
    if ($LASTEXITCODE -ne 0) { Fail "$Step (exit code $LASTEXITCODE)" }
}

# Downloads never hang: each attempt is time-boxed (a stalled read also aborts), 3 retries.
function Save-Download([string]$Uri, [string]$OutFile) {
    for ($Try = 1; $Try -le 3; $Try++) {
        try {
            Invoke-WebRequest -Uri $Uri -OutFile $OutFile -UseBasicParsing -TimeoutSec 900
            return
        } catch {
            Remove-Item $OutFile -Force -ErrorAction SilentlyContinue
            if ($Try -eq 3) { Fail "ダウンロードに失敗しました: $Uri ($($_.Exception.Message))" }
            Write-Host "[WARN] ダウンロードを再試行します ($Try/3): $Uri"
            Start-Sleep -Seconds 5
        }
    }
}

$VisionRuntimeFns = @'
# Image understanding runtime (phase 21, R3): optional. llama.cpp's win-cpu-x64 build needs the
# Visual C++ 2015-2022 x64 runtime (without it llama-server exits 0xC0000135). Any failure only
# warns; the installer/updater still succeeds and uploads keep using standard OCR.
function Test-VisionSkipped {
    return [bool]($env:CI -or $env:GITHUB_ACTIONS -or $env:GR_CI -or $env:GEORHIZOME_SKIP_VISION)
}

# Same time box and retries as Save-Download, but returns $false instead of stopping.
function Save-DownloadOptional([string]$Uri, [string]$OutFile) {
    for ($Try = 1; $Try -le 3; $Try++) {
        try {
            Invoke-WebRequest -Uri $Uri -OutFile $OutFile -UseBasicParsing -TimeoutSec 900
            return $true
        } catch {
            Remove-Item $OutFile -Force -ErrorAction SilentlyContinue
            if ($Try -eq 3) { return $false }
            Start-Sleep -Seconds 5
        }
    }
    return $false
}

function Install-VcRuntime([string]$WorkDir) {
    try {
        $Key = "HKLM:\SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\x64"
        $Present = (Get-ItemProperty -Path $Key -Name Installed -ErrorAction SilentlyContinue).Installed
        if ($Present -eq 1) {
            Write-Host "[INFO] Visual C++ ランタイムを確認しました。"
            return
        }
        Write-Host "[STEP] 画像理解に必要な Visual C++ ランタイムをインストールしています..." -ForegroundColor Gray
        $Exe = "$WorkDir\vc_redist.x64.exe"
        if (-not (Save-DownloadOptional "https://aka.ms/vc14/vc_redist.x64.exe" $Exe)) {
            Write-Warning "Visual C++ ランタイムをダウンロードできませんでした。画像理解は無効のまま、通常の文字認識で動作します。"
            return
        }
        $Sig = Get-AuthenticodeSignature -FilePath $Exe
        if ($Sig.Status -ne "Valid" -or $Sig.SignerCertificate.Subject -notmatch "O=Microsoft Corporation") {
            Remove-Item $Exe -Force -ErrorAction SilentlyContinue
            Write-Warning "Visual C++ ランタイムの署名を確認できませんでした。インストールを中止します。"
            return
        }
        $Admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
        $VcArgs = @("/install", "/quiet", "/norestart")
        if ($Admin) {
            $Proc = Start-Process -FilePath $Exe -ArgumentList $VcArgs -Wait -PassThru
        } else {
            $Proc = Start-Process -FilePath $Exe -ArgumentList $VcArgs -Wait -PassThru -Verb RunAs
        }
        Remove-Item $Exe -Force -ErrorAction SilentlyContinue
        if (($Proc.ExitCode -ne 0) -and ($Proc.ExitCode -ne 3010)) {
            Write-Warning "Visual C++ ランタイムのインストールに失敗しました (exit code $($Proc.ExitCode))。画像理解は通常の文字認識に切り替わります。"
        }
    } catch {
        Write-Warning "Visual C++ ランタイムの処理をスキップしました: $($_.Exception.Message)"
    }
}
'@
Invoke-Expression $VisionRuntimeFns

function Get-Source([string]$Destination) {
    $Zip = "$INSTALL_DIR\repo.zip"
    $Tmp = "$INSTALL_DIR\temp_extract"
    try {
        # GR_UPDATE_ZIP_URL: CI-only seam (URL or local path); unset for users = public main zipball.
        $ZipUrl = if ($env:GR_UPDATE_ZIP_URL) { $env:GR_UPDATE_ZIP_URL } else { "https://api.github.com/repos/BAIZ1D/GeoRhizome_AI-LTS/zipball/main" }
        if ($ZipUrl -match '^https?://') {
            Save-Download $ZipUrl $Zip
        } else {
            Copy-Item -Path (([Uri]$ZipUrl).LocalPath) -Destination $Zip -Force
        }
        if (Test-Path $Tmp) { Remove-Item $Tmp -Recurse -Force }
        Expand-Archive -Path $Zip -DestinationPath $Tmp -Force
        $Extracted = Get-ChildItem $Tmp | Select-Object -First 1
        Copy-Item -Path "$($Extracted.FullName)\*" -Destination $Destination -Recurse -Force
    } catch {
        Fail "ソースコードのダウンロードに失敗しました: $($_.Exception.Message)"
    } finally {
        if (Test-Path $Zip) { Remove-Item $Zip -Force }
        if (Test-Path $Tmp) { Remove-Item $Tmp -Recurse -Force }
    }
}

# Copy a .bat from the source tree with CRLF line endings (cmd.exe labels need CRLF).
function Copy-Bat([string]$From, [string]$To) {
    $Text = [System.IO.File]::ReadAllText($From) -replace "`r?`n", "`r`n"
    [System.IO.File]::WriteAllText($To, $Text, $Utf8NoBom)
}

Write-Host "============================================================" -ForegroundColor Cyan
Write-Host "  GeoRhizome AI Enterprise Edition - System Installer" -ForegroundColor White
Write-Host "============================================================" -ForegroundColor Cyan

# 1. Check Docker
Write-Host "[INFO] 実行環境を確認しています..." -ForegroundColor Gray
if (-Not (Get-Command "docker" -ErrorAction SilentlyContinue)) {
    Fail "Docker Desktop がインストールされていません。https://www.docker.com/products/docker-desktop/"
}
Invoke-Native "Docker Desktop が起動していません" { docker info --format "{{.ServerVersion}}" }
Write-Host "[SUCCESS] Docker Desktop の稼働を確認しました。" -ForegroundColor Green

# 2. Hardware Detection
Write-Host ""
Write-Host "[SYSTEM] ハードウェア・プロファイリングを実行中..." -ForegroundColor Gray
$ComputerInfo = Get-CimInstance Win32_ComputerSystem
$RAM_GB = [math]::Round($ComputerInfo.TotalPhysicalMemory / 1GB)
Write-Host "[SYSTEM] 物理メモリ (RAM): ${RAM_GB} GB" -ForegroundColor White
Write-Host "[NOTICE] 既定モデルは自動でダウンロードされます。変更は「GeoRhizome モデルハブ」から行えます。" -ForegroundColor Yellow
Write-Host "------------------------------------------------------------" -ForegroundColor Cyan

# 3. Setup Directories
$INSTALL_DIR = "$env:USERPROFILE\.georhizome"
$SourceDir = "$INSTALL_DIR\source"
$ModelsDir = "$INSTALL_DIR\storage\models"
foreach ($d in @($INSTALL_DIR, "$INSTALL_DIR\storage", $ModelsDir, $SourceDir, "$INSTALL_DIR\logs")) {
    New-Item -ItemType Directory -Force -Path $d | Out-Null
}
Write-Host "[STEP] インストールディレクトリを構成しています... ($INSTALL_DIR)" -ForegroundColor Gray

# 4. The GHCR image and GitHub repo are public: no token or registry login needed.

# 5. Download the source (services, config, installers)
Write-Host "[STEP] ソースコードをダウンロードしています..." -ForegroundColor Gray
if ($env:GR_LOCAL_SOURCE -and (Test-Path $env:GR_LOCAL_SOURCE)) {
    # Local checkout instead of downloading main from GitHub (CI / offline).
    & robocopy $env:GR_LOCAL_SOURCE $SourceDir /E /XD ".git" "node_modules" ".venv" ".claude" "$env:GR_LOCAL_SOURCE\models" /NFL /NDL /NJH /NJS /NP
    if ($LASTEXITCODE -ge 8) { Fail "ローカルソースのコピーに失敗しました (robocopy exit code $LASTEXITCODE)" }
    $global:LASTEXITCODE = 0
} else {
    Get-Source $SourceDir
}
# The updater follows the same source (a branch install keeps updating from that branch).
if ($env:GR_UPDATE_ZIP_URL) { [System.IO.File]::WriteAllText("$INSTALL_DIR\source_url", $env:GR_UPDATE_ZIP_URL) } else { Remove-Item "$INSTALL_DIR\source_url" -Force -ErrorAction SilentlyContinue }
if (Test-Path "$SourceDir\models") { Remove-Item "$SourceDir\models" -Recurse -Force }
New-Item -ItemType Junction -Path "$SourceDir\models" -Target $ModelsDir | Out-Null

# 6. Compose file (model preferences live in server\.env, which the Model Hub updates)
# Single shipped template (restart "no": the container runs only while the launcher runs, D-01).
Copy-Item -Path "$SourceDir\installers\georhizome-compose.yml" -Destination "$INSTALL_DIR\docker-compose.yml" -Force
# GR_IMAGE_TAG: test seam (e.g. ci-windows-e2e, built by docker-build.yml from that branch).
# Compose auto-loads docker-compose.override.yml; unset = shipped template's :latest.
if ($env:GR_IMAGE_TAG) {
    $Img = "ghcr.io/baiz1d/georhizome_ai-lts:$($env:GR_IMAGE_TAG)"
    $Override = "services:`n  georhizome-core:`n    image: $Img`n"
    [System.IO.File]::WriteAllText("$INSTALL_DIR\docker-compose.override.yml", $Override)
} else {
    Remove-Item "$INSTALL_DIR\docker-compose.override.yml" -Force -ErrorAction SilentlyContinue
}

# 7. Python runtime (torch==2.5.1 ships wheels for Python <=3.12; PyMuPDF/pymupdf4llm 2.2 need >=3.11)
Write-Host "[STEP] AI推論エンジンのネイティブ環境を構築中 (Python / CPU)..." -ForegroundColor Cyan
$PyExe = $null
$PyArgs = @()
$VersionCheck = "import sys; sys.exit(0 if (3, 10) <= sys.version_info[:2] < (3, 13) else 1)"
if (Get-Command "py" -ErrorAction SilentlyContinue) {
    foreach ($v in @("-3.12", "-3.11", "-3.10")) {
        & py $v -c $VersionCheck
        if ($LASTEXITCODE -eq 0) { $PyExe = "py"; $PyArgs = @($v); break }
    }
}
if (-not $PyExe -and (Get-Command "python" -ErrorAction SilentlyContinue)) {
    & python -c $VersionCheck
    if ($LASTEXITCODE -eq 0) { $PyExe = "python" }
}
if (-not $PyExe) {
    Fail "Python 3.10〜3.12 が見つかりません (Python 3.10 以上が必要、torch 2.5.1 は 3.13 以降未対応)。python.org から 3.12 をインストールしてください。"
}

Set-Location $SourceDir
$VenvPy = "$SourceDir\.venv\Scripts\python.exe"
if (Test-Path $VenvPy) {
    & $VenvPy -c $VersionCheck
    if ($LASTEXITCODE -ne 0) { Remove-Item "$SourceDir\.venv" -Recurse -Force }
}
Invoke-Native "venv の作成に失敗しました" { & $PyExe @PyArgs -m venv .venv }
# Native OCR (default path) needs PyMuPDF/pymupdf4llm 2.2, which require Python 3.11 or 3.12.
$OcrVersionCheck = "import sys; sys.exit(0 if (3, 11) <= sys.version_info[:2] < (3, 13) else 1)"
& $VenvPy -c $OcrVersionCheck
if ($LASTEXITCODE -ne 0) {
    Fail "ネイティブOCR (PyMuPDF 2.2) には Python 3.11 または 3.12 が必要です (Python 3.10 は未対応)。python.org から 3.12 をインストールしてください。"
}

Write-Host "   依存パッケージをインストールしています (数分かかる場合があります)..." -ForegroundColor Yellow
Invoke-Native "pip の更新に失敗しました" { & $VenvPy -m pip install --upgrade pip }
# CPU torch is the default (D-19); another index (e.g. cu121) only via explicit GR_TORCH_INDEX.
$TorchIndex = $env:GR_TORCH_INDEX
if (-not $TorchIndex) { $TorchIndex = "https://download.pytorch.org/whl/cpu" }
if ($TorchIndex.TrimEnd("/").EndsWith("/cpu")) {
    Invoke-Native "torch のインストールに失敗しました" { & $VenvPy -m pip install torch==2.5.1+cpu torchvision==0.20.1+cpu torchaudio==2.5.1+cpu --index-url $TorchIndex }
} else {
    Invoke-Native "torch のインストールに失敗しました" { & $VenvPy -m pip install torch==2.5.1 torchvision==0.20.1 torchaudio==2.5.1 --index-url $TorchIndex }
}
Invoke-Native "llama-cpp-python のインストールに失敗しました" { & $VenvPy -m pip install "llama-cpp-python[server]==0.3.19" --only-binary llama-cpp-python --extra-index-url https://abetlen.github.io/llama-cpp-python/whl/cpu }
Invoke-Native "依存パッケージのインストールに失敗しました" { & $VenvPy -m pip install "transformers==5.18.0" "sentence-transformers==6.1.0" "huggingface_hub>=1.31,<2" fastapi uvicorn psutil pyyaml requests }
# Sparse (SPLADE) tokenizer deps: sdist-only unidic-lite (built from source; binary-only mode must not be used).
Invoke-Native "形態素解析パッケージのインストールに失敗しました" { & $VenvPy -m pip install "fugashi==1.5.2" "unidic-lite==1.0.8" }
# 7b. Native OCR (default path, D-20): per-user Tesseract + jpn/jpn_vert tessdata + pinned PyMuPDF stack.
# Works without elevation; choco is used only when elevated and available. Pins: 16-PACKAGE-PINS.md.
Write-Host "[STEP] ネイティブOCR (Tesseract / PyMuPDF) を構成しています..." -ForegroundColor Cyan
[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
$TesseractChocoVersion = "5.5.3.20260724"
$TesseractExeUrl = "https://github.com/UB-Mannheim/tesseract/releases/download/v5.4.0.20240606/tesseract-ocr-w64-setup-5.4.0.20240606.exe"
$TesseractExeSha256 = "c885fff6998e0608ba4bb8ab51436e1c6775c2bafc2559a19b423e18678b60c9"
$TessdataBase = "https://raw.githubusercontent.com/tesseract-ocr/tessdata_best/e12c65a915945e4c28e237a9b52bc4a8f39a0cec"
$TessdataSha256 = @{
    "jpn.traineddata"      = "36bdf9ac823f5911e624c30d0553e890b8abc7c31a65b3ef14da943658c40b79"
    "jpn_vert.traineddata" = "1258be6eb2a9851f18043234ad18cca13ed32690bfff62b335c898bbea371548"
}

function Test-FileSha256([string]$Path, [string]$Expected) {
    $Actual = (Get-FileHash -Path $Path -Algorithm SHA256).Hash
    return ($Actual -eq $Expected.ToUpper())
}

$IsElevated = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
$TessDir = $null
$UserTessDir = "$env:LOCALAPPDATA\Programs\Tesseract-OCR"
if (Test-Path "$UserTessDir\tesseract.exe") {
    $TessDir = $UserTessDir
} elseif ($IsElevated -and (Get-Command "choco" -ErrorAction SilentlyContinue)) {
    Invoke-Native "Tesseract (choco) のインストールに失敗しました" { choco install tesseract --version $TesseractChocoVersion -y --no-progress }
    $TessDir = "$env:ProgramFiles\Tesseract-OCR"
} else {
    $TessInstaller = "$INSTALL_DIR\tesseract-setup.exe"
    Save-Download $TesseractExeUrl $TessInstaller
    if (-not (Test-FileSha256 $TessInstaller $TesseractExeSha256)) {
        Remove-Item $TessInstaller -Force
        Fail "Tesseract インストーラの SHA256 が一致しません。"
    }
    # /D must be the last argument; per-user directory, no UAC prompt.
    $Proc = Start-Process -FilePath $TessInstaller -ArgumentList @("/S", "/D=$UserTessDir") -Wait -PassThru
    Remove-Item $TessInstaller -Force
    if ($Proc.ExitCode -ne 0) { Fail "Tesseract のインストールに失敗しました (exit code $($Proc.ExitCode))。管理者権限なしでは実行できない可能性があります。" }
    $TessDir = $UserTessDir
}
if (-not (Test-Path "$TessDir\tesseract.exe")) { Fail "tesseract.exe が見つかりません: $TessDir" }

$TessdataDir = "$INSTALL_DIR\tessdata"
New-Item -ItemType Directory -Force -Path $TessdataDir | Out-Null
foreach ($Name in $TessdataSha256.Keys) {
    $Dest = "$TessdataDir\$Name"
    if (-not ((Test-Path $Dest) -and (Test-FileSha256 $Dest $TessdataSha256[$Name]))) {
        Save-Download "$TessdataBase/$Name" $Dest
        if (-not (Test-FileSha256 $Dest $TessdataSha256[$Name])) {
            Remove-Item $Dest -Force
            Fail "$Name の SHA256 が一致しません。"
        }
    }
}

# Environment: process + User scope only (never Machine).
$env:TESSDATA_PREFIX = $TessdataDir
[Environment]::SetEnvironmentVariable("TESSDATA_PREFIX", $TessdataDir, "User")
$UserPath = [Environment]::GetEnvironmentVariable("Path", "User")
if (-not $UserPath) { $UserPath = "" }
if (($UserPath -split ";") -notcontains $TessDir) {
    [Environment]::SetEnvironmentVariable("Path", ($UserPath.TrimEnd(";") + ";" + $TessDir), "User")
}
if (($env:PATH -split ";") -notcontains $TessDir) { $env:PATH = "$TessDir;$env:PATH" }
if ($env:GITHUB_ENV) { Add-Content -Path $env:GITHUB_ENV -Value "TESSDATA_PREFIX=$TessdataDir" }
if ($env:GITHUB_PATH) { Add-Content -Path $env:GITHUB_PATH -Value $TessDir }

$Langs = (& "$TessDir\tesseract.exe" --list-langs 2>&1) | Out-String
if ($LASTEXITCODE -ne 0) { Fail "tesseract --list-langs に失敗しました (exit code $LASTEXITCODE)" }
if (($Langs -notmatch "(?m)^jpn\s*$") -or ($Langs -notmatch "(?m)^jpn_vert\s*$")) {
    Fail "Tesseract に jpn / jpn_vert 言語データが認識されていません: $Langs"
}
Invoke-Native "OCR パッケージのインストールに失敗しました" { & $VenvPy -m pip install PyMuPDF==2.2 pymupdf4llm==2.2 pytesseract==0.3.13 }
Write-Host "   ネイティブAI環境の構築が完了しました。" -ForegroundColor Green

# 8. server\.env (created if missing, UTF-8 without BOM) + legacy-default migration on re-install
$Helper = "$SourceDir\installers\georhizome_setup.py"
$ServerEnv = "$SourceDir\georhizome-ai-source\server\.env"
Invoke-Native "server\.env の生成に失敗しました" { & $VenvPy $Helper write-env --env $ServerEnv }
Invoke-Native "設定の移行に失敗しました" { & $VenvPy $Helper migrate --env $ServerEnv }

# 8b. Image understanding runtime (optional, R3): skipped in CI; failures only warn.
if (Test-VisionSkipped) {
    Write-Host "[INFO] CI 環境のため、画像理解ランタイムの準備をスキップします。" -ForegroundColor Gray
} else {
    Install-VcRuntime $INSTALL_DIR
}

# 9. Default models: LLM GGUF -> storage\models, embedder + reranker -> default HF cache.
# The helper also fetches the optional vision model + llama.cpp (warn-only, rc 0, skipped in CI).
Write-Host "[STEP] デフォルトのAIモデルをダウンロードしています (初期化用)..." -ForegroundColor Gray
Invoke-Native "モデルのダウンロードに失敗しました" { & $VenvPy "$SourceDir\installers\georhizome_setup.py" download --models-dir $ModelsDir }

# 10. Launcher + OTA updater
Copy-Bat "$SourceDir\installers\start_georhizome.bat" "$INSTALL_DIR\start_georhizome.bat"

$UpdatePs1 = @'
$ErrorActionPreference = "Stop"
$GR = "$env:USERPROFILE\.georhizome"
$Utf8NoBom = [System.Text.UTF8Encoding]::new($false)
function Check([string]$Step) { if ($LASTEXITCODE -ne 0) { throw "$Step failed (exit code $LASTEXITCODE)" } }
try {
    Write-Host "[INFO] GeoRhizome AI のアップデートを確認しています..."
    Set-Location $GR
    Write-Host "[INFO] ネイティブAIエンジンのアップデートを確認しています..."
    $Zip = "$GR\repo.zip"; $Tmp = "$GR\temp_extract"
    # GR_UPDATE_ZIP_URL: CI-only seam (URL or local path); unset for users = public main zipball.
    $ZipUrl = if ($env:GR_UPDATE_ZIP_URL) { $env:GR_UPDATE_ZIP_URL } elseif (Test-Path "$GR\source_url") { ([System.IO.File]::ReadAllText("$GR\source_url")).Trim() } else { "https://api.github.com/repos/BAIZ1D/GeoRhizome_AI-LTS/zipball/main" }
    if ($ZipUrl -match '^https?://') { for ($Try = 1; $Try -le 3; $Try++) { try { Invoke-WebRequest -Uri $ZipUrl -OutFile $Zip -UseBasicParsing -TimeoutSec 900; break } catch { Remove-Item $Zip -Force -ErrorAction SilentlyContinue; if ($Try -eq 3) { throw }; Start-Sleep -Seconds 5 } } } else { Copy-Item -Path (([Uri]$ZipUrl).LocalPath) -Destination $Zip -Force }
    if (Test-Path $Tmp) { Remove-Item $Tmp -Recurse -Force }
    Expand-Archive -Path $Zip -DestinationPath $Tmp -Force
    $Extracted = Get-ChildItem $Tmp | Select-Object -First 1
    Copy-Item -Path "$($Extracted.FullName)\*" -Destination "$GR\source" -Recurse -Force
    Remove-Item $Zip -Force; Remove-Item $Tmp -Recurse -Force
    # Refresh the compose file from the shipped template (restart "no", D-01) before pulling.
    Copy-Item -Path "$GR\source\installers\georhizome-compose.yml" -Destination "$GR\docker-compose.yml" -Force
    docker compose pull; Check "docker compose pull"
    $Bat = [System.IO.File]::ReadAllText("$GR\source\installers\start_georhizome.bat") -replace "`r?`n", "`r`n"
    [System.IO.File]::WriteAllText("$GR\start_georhizome.bat", $Bat, $Utf8NoBom)
    if (-not (Test-VisionSkipped)) { Install-VcRuntime $GR }
    & "$GR\source\.venv\Scripts\python.exe" "$GR\source\installers\georhizome_setup.py" download --models-dir "$GR\storage\models"; Check "download"
    & "$GR\source\.venv\Scripts\python.exe" "$GR\source\installers\georhizome_setup.py" migrate --env "$GR\source\georhizome-ai-source\server\.env"; Check "migrate"
    Write-Host "[SUCCESS] アップデートが完了しました！ GeoRhizome AI を一度閉じて、再度起動してください。" -ForegroundColor Green
} catch {
    Write-Host "[ERROR] アップデートに失敗しました: $($_.Exception.Message)" -ForegroundColor Red
}
'@
# The updater reuses the same vision runtime functions (defined once above).
[System.IO.File]::WriteAllText("$INSTALL_DIR\update_georhizome.ps1", $VisionRuntimeFns + "`n" + $UpdatePs1, [System.Text.UTF8Encoding]::new($true))
$UpdateBat = "@echo off`r`nchcp 65001 >nul`r`npowershell -NoProfile -ExecutionPolicy Bypass -File `"%~dp0update_georhizome.ps1`"`r`npause`r`n"
[System.IO.File]::WriteAllText("$INSTALL_DIR\update_georhizome.bat", $UpdateBat, $Utf8NoBom)

# 11. Desktop shortcuts
Write-Host "[STEP] デスクトップにショートカットを作成しています..." -ForegroundColor Gray
Copy-Item -Path "$SourceDir\installers\georhizome.ico" -Destination "$INSTALL_DIR\georhizome.ico" -Force
$WshShell = New-Object -comObject WScript.Shell
$DesktopPath = [System.Environment]::GetFolderPath('Desktop')
if (-not $DesktopPath) { Fail "デスクトップフォルダが見つかりません。" }
$Shortcut = $WshShell.CreateShortcut("$DesktopPath\GeoRhizome AI.lnk")
$Shortcut.TargetPath = "$INSTALL_DIR\start_georhizome.bat"
$Shortcut.WorkingDirectory = "$INSTALL_DIR"
$Shortcut.IconLocation = "$INSTALL_DIR\georhizome.ico,0"
$Shortcut.Description = "GeoRhizome AI を起動します"
$Shortcut.Save()
$UpdateShortcut = $WshShell.CreateShortcut("$DesktopPath\Update GeoRhizome AI.lnk")
$UpdateShortcut.TargetPath = "$INSTALL_DIR\update_georhizome.bat"
$UpdateShortcut.WorkingDirectory = "$INSTALL_DIR"
$UpdateShortcut.IconLocation = "$INSTALL_DIR\georhizome.ico,0"
$UpdateShortcut.Description = "GeoRhizome AI を更新します"
$UpdateShortcut.Save()

# 12. Container image
Write-Host "[STEP] クラスタの初期化とコンテナのダウンロードを開始します..." -ForegroundColor Gray
Set-Location $INSTALL_DIR
if (-not $SkipImagePull) {
    Invoke-Native "docker compose pull に失敗しました" { docker compose pull }
}

Write-Host "------------------------------------------------------------" -ForegroundColor Cyan
Write-Host "[SUCCESS] GeoRhizome AI のインストールが正常に完了しました。" -ForegroundColor Green
Write-Host "[INFO] デスクトップの「GeoRhizome AI」アイコンから起動できます！" -ForegroundColor Yellow
Write-Host "============================================================" -ForegroundColor Cyan
if (-not $Unattended) {
    Write-Host "Press any key to exit..." -ForegroundColor Cyan
    $null = $Host.UI.RawUI.ReadKey('NoEcho,IncludeKeyDown')
}
