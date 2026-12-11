#!/bin/bash
# GeoRhizome AI - Mac/Linux Installer
# Default models (LLM, embedder, reranker) come from config/app_config.json via
# installers/georhizome_setup.py; nothing model-specific is hardcoded here.
set -eo pipefail

fail() { echo "[ERROR] $*" >&2; exit 1; }
# Time-boxed, retried download to a file (never piped into tar: a retry mid-stream would corrupt it).
# Aborts a stalled transfer (<1 KB/s for 60 s) and caps each attempt at 900 s; 3 retries.
CURL_DL() { # CURL_DL <url> <out-file>
    curl -fsSL --connect-timeout 20 --max-time 900 --speed-limit 1024 --speed-time 60 --retry 3 --retry-delay 5 --retry-all-errors -o "$2" "$1"
}
trap 'echo "[ERROR] インストールが失敗しました (line $LINENO)。上記のエラー出力を確認してください。" >&2' ERR

echo "============================================================"
echo "  GeoRhizome AI Enterprise Edition - System Installer"
echo "============================================================"

# 1. Check Docker
echo "[INFO] 実行環境を確認しています..."
if ! docker info > /dev/null 2>&1; then
    echo "[ERROR] Docker Desktop が起動していないか、インストールされていません。"
    echo "[ERROR] 以下のリンクよりインストールし、再実行してください。"
    echo "        https://www.docker.com/products/docker-desktop/"
    exit 1
fi
echo "[SUCCESS] Docker Desktop の稼働を確認しました。"

echo ""
# 2. Hardware Detection
echo "[SYSTEM] ハードウェア・プロファイリングを実行中..."
OS_TYPE=$(uname)
if [ "$OS_TYPE" = "Darwin" ]; then
    RAM_BYTES=$(sysctl -n hw.memsize)
else
    RAM_BYTES=$(awk '/MemTotal/ {printf "%d \n", $2 * 1024}' /proc/meminfo)
fi
RAM_GB=$((RAM_BYTES / 1024 / 1024 / 1024))
echo "[SYSTEM] 物理メモリ (RAM): ${RAM_GB} GB"
echo "[NOTICE] 既定モデルは自動でダウンロードされます。変更は「GeoRhizome モデルハブ」から行えます。"
echo "------------------------------------------------------------"

# 3. Setup Directories
INSTALL_DIR="$HOME/.georhizome"
SOURCE_DIR="$INSTALL_DIR/source"
MODELS_DIR="$INSTALL_DIR/storage/models"
mkdir -p "$INSTALL_DIR/storage" "$MODELS_DIR" "$SOURCE_DIR" "$INSTALL_DIR/logs"
echo "[STEP] インストールディレクトリを構成しています... ($INSTALL_DIR)"

# 4. The GHCR image and GitHub repo are public: no token or registry login needed.

# 5. Download the source (services, config, installers)
echo "[STEP] ソースコードをダウンロードしています..."
# GR_SOURCE_URL: dev/test seam (tarball URL or local .tar.gz); unset = public main tarball.
SRC_URL="${GR_SOURCE_URL:-https://api.github.com/repos/BAIZ1D/GeoRhizome_AI-LTS/tarball/main}"
if [ -f "$SRC_URL" ]; then
    tar -xzf "$SRC_URL" -C "$SOURCE_DIR" --strip-components=1
else
    CURL_DL "$SRC_URL" "$INSTALL_DIR/source.tar.gz" || fail "ソースコードのダウンロードに失敗しました。"
    tar -xzf "$INSTALL_DIR/source.tar.gz" -C "$SOURCE_DIR" --strip-components=1
    rm -f "$INSTALL_DIR/source.tar.gz"
fi
# The updater follows the same source (branch installs keep updating from that branch).
if [ -n "${GR_SOURCE_URL:-}" ]; then echo "$SRC_URL" > "$INSTALL_DIR/source_url"; else rm -f "$INSTALL_DIR/source_url"; fi
rm -rf "$SOURCE_DIR/models"
ln -s "$MODELS_DIR" "$SOURCE_DIR/models"

# 6. Compose file (model preferences live in server/.env, which the Model Hub updates)
# Single shipped template (restart "no": the container runs only while the launcher runs, D-01).
cp "$SOURCE_DIR/installers/georhizome-compose.yml" "$INSTALL_DIR/docker-compose.yml"
# GR_IMAGE_TAG: dev/test seam (e.g. mac-installer-parity, built by docker-build.yml from that branch).
# Compose auto-loads docker-compose.override.yml; unset = shipped template's :latest.
if [ -n "${GR_IMAGE_TAG:-}" ]; then
    printf 'services:\n  georhizome-core:\n    image: %s\n' "ghcr.io/baiz1d/georhizome_ai-lts:${GR_IMAGE_TAG}" > "$INSTALL_DIR/docker-compose.override.yml"
else
    rm -f "$INSTALL_DIR/docker-compose.override.yml"
fi

# 7. Python runtime (torch==2.5.1 ships wheels for Python 3.10-3.12 only)
echo "[STEP] AI推論エンジンのネイティブ環境を構築中 (Python / Metal API)..."
PYTHON_BIN=""
for cand in python3.12 python3.11 python3.10 python3; do
    if command -v "$cand" > /dev/null 2>&1 && "$cand" -c "import sys; sys.exit(0 if (3, 10) <= sys.version_info[:2] < (3, 13) else 1)"; then
        PYTHON_BIN="$cand"
        break
    fi
done
[ -n "$PYTHON_BIN" ] || fail "Python 3.10〜3.12 が見つかりません (Python 3.10 以上が必要、torch 2.5.1 は 3.13 以降未対応)。例: brew install python@3.12"
echo "[INFO] Python: $("$PYTHON_BIN" --version)"

cd "$SOURCE_DIR"
if [ -x .venv/bin/python3 ] && ! .venv/bin/python3 -c "import sys; sys.exit(0 if (3, 10) <= sys.version_info[:2] < (3, 13) else 1)"; then
    echo "[INFO] 既存の .venv は非対応の Python のため再作成します。"
    rm -rf .venv
fi
"$PYTHON_BIN" -m venv .venv
VENV_PYTHON="$SOURCE_DIR/.venv/bin/python3"
HELPER="$SOURCE_DIR/installers/georhizome_setup.py"

echo "   依存パッケージをインストールしています (数分かかる場合があります)..."
"$VENV_PYTHON" -m pip install --upgrade pip
"$VENV_PYTHON" -m pip install torch==2.5.1 torchvision==0.20.1 torchaudio==2.5.1
if [ "$OS_TYPE" = "Darwin" ]; then
    CMAKE_ARGS="-DGGML_METAL=on" "$VENV_PYTHON" -m pip install "llama-cpp-python[server]==0.3.19" --only-binary llama-cpp-python \
        --extra-index-url https://abetlen.github.io/llama-cpp-python/whl/metal
else
    "$VENV_PYTHON" -m pip install "llama-cpp-python[server]==0.3.19"
fi
"$VENV_PYTHON" -m pip install "transformers==5.18.0" "sentence-transformers==6.1.0" "huggingface_hub>=1.31,<2" \
    fastapi uvicorn psutil pyyaml requests
# Sparse (SPLADE) tokenizer deps: sdist-only unidic-lite (built from source; binary-only mode must not be used).
"$VENV_PYTHON" -m pip install "fugashi==1.5.2" "unidic-lite==1.0.8" || { echo "[ERROR] 形態素解析パッケージ (fugashi/unidic-lite) のインストールに失敗しました"; exit 1; }

# 7b. Native OCR: Tesseract + pinned jpn/jpn_vert tessdata_best + pinned PyMuPDF stack (same pins as install.ps1).
echo "[STEP] ネイティブOCR (Tesseract / PyMuPDF) を構成しています..."
if ! command -v tesseract > /dev/null 2>&1; then
    if [ "$OS_TYPE" = "Darwin" ] && command -v brew > /dev/null 2>&1; then
        brew install tesseract || fail "Tesseract のインストールに失敗しました。手動で brew install tesseract を実行してください。"
    else
        fail "tesseract が見つかりません。brew install tesseract (Linux はパッケージマネージャ) でインストールしてから再実行してください。"
    fi
fi
TESSDATA_BASE="https://raw.githubusercontent.com/tesseract-ocr/tessdata_best/e12c65a915945e4c28e237a9b52bc4a8f39a0cec"
TESSDATA_DIR="$INSTALL_DIR/tessdata"
mkdir -p "$TESSDATA_DIR"
tessdata_sha() {
    case "$1" in
        jpn.traineddata) echo "36bdf9ac823f5911e624c30d0553e890b8abc7c31a65b3ef14da943658c40b79" ;;
        jpn_vert.traineddata) echo "1258be6eb2a9851f18043234ad18cca13ed32690bfff62b335c898bbea371548" ;;
    esac
}
sha_ok() { [ -f "$1" ] && [ "$(shasum -a 256 "$1" | awk '{print $1}')" = "$2" ]; }
for TD_NAME in jpn.traineddata jpn_vert.traineddata; do
    TD_DEST="$TESSDATA_DIR/$TD_NAME"
    TD_SHA="$(tessdata_sha "$TD_NAME")"
    if ! sha_ok "$TD_DEST" "$TD_SHA"; then
        CURL_DL "$TESSDATA_BASE/$TD_NAME" "$TD_DEST" || { rm -f "$TD_DEST"; fail "$TD_NAME のダウンロードに失敗しました。"; }
        if ! sha_ok "$TD_DEST" "$TD_SHA"; then
            rm -f "$TD_DEST"
            fail "$TD_NAME の SHA256 が一致しません。"
        fi
    fi
done
# Process scope only; the launcher exports TESSDATA_PREFIX itself (no shell rc edits).
export TESSDATA_PREFIX="$TESSDATA_DIR"
TESS_LANGS="$(tesseract --list-langs 2>&1)" || fail "tesseract --list-langs に失敗しました。"
if ! grep -q '^jpn$' <<< "$TESS_LANGS" || ! grep -q '^jpn_vert$' <<< "$TESS_LANGS"; then
    fail "Tesseract に jpn / jpn_vert 言語データが認識されていません: $TESS_LANGS"
fi
"$VENV_PYTHON" -m pip install PyMuPDF==2.2 pymupdf4llm==2.2 pytesseract==0.3.13 || fail "OCR パッケージのインストールに失敗しました"
echo "   ネイティブAI環境の構築が完了しました。"

# 8. server/.env (created if missing) + legacy-default migration on re-install
SERVER_ENV="$SOURCE_DIR/georhizome-ai-source/server/.env"
"$VENV_PYTHON" "$HELPER" write-env --env "$SERVER_ENV"
"$VENV_PYTHON" "$HELPER" migrate --env "$SERVER_ENV"

if [ -n "${CI:-}" ] || [ -n "${GITHUB_ACTIONS:-}" ]; then
    echo "[INFO] CI 環境のため、画像理解 (vision) モデルと llama.cpp の取得はスキップされます。"
fi

# 9. Default models: LLM GGUF -> storage/models, embedder + reranker -> default HF cache.
# The helper also fetches the optional vision model + llama.cpp macos-arm64 (Metal) build: warn-only,
# exit 0 on failure, skipped when CI / GITHUB_ACTIONS is set. Only the core models are fatal (3 tries).
echo "[STEP] デフォルトのAIモデルをダウンロードしています (初期化用)..."
DL_OK=0
for attempt in 1 2 3; do
    if "$VENV_PYTHON" "$SOURCE_DIR/installers/georhizome_setup.py" download --models-dir "$MODELS_DIR"; then
        DL_OK=1
        break
    fi
    echo "[WARN] モデルのダウンロードを再試行します ($attempt/3)"
    sleep 5
done
[ "$DL_OK" = "1" ] || { echo "[ERROR] モデルのダウンロードに失敗しました"; exit 1; }

# 10. Launcher + OTA updater
cp "$SOURCE_DIR/installers/start_georhizome.command" "$INSTALL_DIR/start_georhizome.command"
chmod +x "$INSTALL_DIR/start_georhizome.command"

cat << 'EOF_UPDATE' > "$INSTALL_DIR/update_georhizome.command"
#!/bin/bash
set -eo pipefail
trap 'echo "[ERROR] アップデートに失敗しました (line $LINENO)。" >&2; sleep 10' ERR
GR="$HOME/.georhizome"
CURL_DL() { # CURL_DL <url> <out-file>: time-boxed, 3 retries, file (not pipe)
    curl -fsSL --connect-timeout 20 --max-time 900 --speed-limit 1024 --speed-time 60 --retry 3 --retry-delay 5 --retry-all-errors -o "$2" "$1"
}
echo "------------------------------------------------------------"
echo "[INFO] GeoRhizome AI のアップデートを確認しています..."
cd "$GR"
echo "[INFO] ネイティブAIエンジンのアップデートを確認しています..."
SRC_URL="$(cat "$GR/source_url" 2>/dev/null || echo https://api.github.com/repos/BAIZ1D/GeoRhizome_AI-LTS/tarball/main)"
if [ -f "$SRC_URL" ]; then
    tar -xzf "$SRC_URL" -C "$GR/source" --strip-components=1
else
    CURL_DL "$SRC_URL" "$GR/source.tar.gz"
    tar -xzf "$GR/source.tar.gz" -C "$GR/source" --strip-components=1
    rm -f "$GR/source.tar.gz"
fi
# Refresh the compose file from the shipped template (restart "no", D-01) before pulling.
cp "$GR/source/installers/georhizome-compose.yml" "$GR/docker-compose.yml"
docker compose pull
cp "$GR/source/installers/start_georhizome.command" "$GR/start_georhizome.command"
chmod +x "$GR/start_georhizome.command"
# Also refreshes the optional vision model + llama.cpp (warn-only, exit 0 on failure).
"$GR/source/.venv/bin/python3" "$GR/source/installers/georhizome_setup.py" download --models-dir "$GR/storage/models" || { echo "[ERROR] model download failed"; exit 1; }
"$GR/source/.venv/bin/python3" "$GR/source/installers/georhizome_setup.py" migrate --env "$GR/source/georhizome-ai-source/server/.env"
echo ""
echo "[SUCCESS] アップデートが完了しました！"
echo "最新の機能を利用するには、現在開いている GeoRhizome AI を一度閉じて、再度起動してください。"
echo "------------------------------------------------------------"
sleep 5
EOF_UPDATE
chmod +x "$INSTALL_DIR/update_georhizome.command"

# 11. Desktop shortcuts
echo "[STEP] デスクトップにショートカットを作成しています..."
if [ "$OS_TYPE" = "Darwin" ]; then
    APP_ICON="$SOURCE_DIR/installers/georhizome.icns"
    rm -rf "$HOME/Desktop/GeoRhizome AI.app" "$HOME/Desktop/Update GeoRhizome AI.app"
    osacompile -e "do shell script \"open \\\"$INSTALL_DIR/start_georhizome.command\\\"\"" -o "$HOME/Desktop/GeoRhizome AI.app"
    cp "$APP_ICON" "$HOME/Desktop/GeoRhizome AI.app/Contents/Resources/applet.icns"
    touch "$HOME/Desktop/GeoRhizome AI.app"
    osacompile -e "do shell script \"open \\\"$INSTALL_DIR/update_georhizome.command\\\"\"" -o "$HOME/Desktop/Update GeoRhizome AI.app"
    cp "$APP_ICON" "$HOME/Desktop/Update GeoRhizome AI.app/Contents/Resources/applet.icns"
    touch "$HOME/Desktop/Update GeoRhizome AI.app"
else
    cat << 'EOF_LINUX' > "$HOME/Desktop/GeoRhizome_AI.desktop"
[Desktop Entry]
Name=GeoRhizome AI
Exec=sh -c 'cd ~/.georhizome && ./start_georhizome.command'
Terminal=true
Type=Application
EOF_LINUX
    chmod +x "$HOME/Desktop/GeoRhizome_AI.desktop"

    cat << 'EOF_LINUX_UPD' > "$HOME/Desktop/Update_GeoRhizome_AI.desktop"
[Desktop Entry]
Name=Update GeoRhizome AI
Exec=sh -c 'cd ~/.georhizome && ./update_georhizome.command'
Terminal=true
Type=Application
EOF_LINUX_UPD
    chmod +x "$HOME/Desktop/Update_GeoRhizome_AI.desktop"
fi

# 12. Container image
echo "[STEP] クラスタの初期化とコンテナのダウンロードを開始します..."
cd "$INSTALL_DIR"
docker compose pull

echo "------------------------------------------------------------"
echo "[SUCCESS] GeoRhizome AI のインストールが正常に完了しました。"
echo "[INFO] デスクトップの「GeoRhizome AI」アイコンから起動できます！"
echo "============================================================"
