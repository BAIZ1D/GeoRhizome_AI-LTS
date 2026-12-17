#!/bin/bash
# GeoRhizome AI launcher (macOS/Linux). The chat model is resolved from config
# (active_models.json -> app_config.json llm) by installers/georhizome_setup.py.
# Homebrew dirs are appended (not prepended) so an existing PATH order is kept.
export PATH="$PATH:/opt/homebrew/bin:/usr/local/bin"
# GR_HOME / GR_CI / GR_UNATTENDED / GR_STOP_FLAG / GR_OPEN_CMD are test/CI seams mirroring
# start_georhizome.bat; end users never set them.
GR="${GR_HOME:-$HOME/.georhizome}"
if [ -n "$GR_CI" ]; then
    GR_UNATTENDED=1
    GR_STOP_FLAG=1
fi
SRC="$GR/source"
VENV_PYTHON="$SRC/.venv/bin/python3"
HELPER="$SRC/installers/georhizome_setup.py"
LOG_DIR="$GR/logs"
mkdir -p "$LOG_DIR"

echo "============================================================"
echo "  GeoRhizome AI Enterprise Edition - 起動ツール"
echo "============================================================"
cd "$GR" || exit 1

# Single instance + startup cleanup: stop a previous launcher (and its watchdog), then kill stale
# 8000-8005 / 8105 listeners. Runs before the stale flags are cleared and before any service starts.
"$VENV_PYTHON" "$HELPER" startup-cleanup --gr "$GR" \
    || echo "[WARN] 前回の起動の終了処理に失敗しました。"

# Clean shutdown (Enter / window close / Cmd-Q / SIGHUP / SIGTERM / SIGINT): runs once.
CLEANUP_DONE=0
cleanup() {
    [ "$CLEANUP_DONE" = "1" ] && return 0
    CLEANUP_DONE=1
    trap '' HUP TERM INT
    echo "[INFO] GeoRhizome AI をシャットダウンしています..."
    docker compose down >> "$LOG_DIR/docker.log" 2>&1
    # Kills only LISTENING owners of 8000-8005 (no broad process-name match).
    "$VENV_PYTHON" "$HELPER" teardown --gr "$GR"
    : > "$GR/shutdown.done"
    echo "[SUCCESS] シャットダウンが完了しました。"
}
rm -f "$GR/shutdown.done" "$GR/stop.flag"
# Fallback for kill -9 of this shell: detached watchdog tears down when $$ disappears.
"$VENV_PYTHON" "$HELPER" spawn-watchdog --gr "$GR" --pid $$ \
    || echo "[WARN] 終了監視プロセスを起動できませんでした。"
trap 'cleanup; exit 0' HUP TERM INT
trap cleanup EXIT

[ -d "$GR/tessdata" ] && export TESSDATA_PREFIX="$GR/tessdata"
export PYTORCH_ENABLE_MPS_FALLBACK=1

"$VENV_PYTHON" "$HELPER" write-env --env "$SRC/georhizome-ai-source/server/.env" \
    || echo "[WARN] server/.env の生成に失敗しました。"

echo "[INFO] ネイティブAI推論サーバーを起動しています... (ログ: $LOG_DIR)"
nohup "$VENV_PYTHON" "$SRC/services/local_bge_server.py" > "$LOG_DIR/bge.log" 2>&1 &
nohup "$VENV_PYTHON" "$SRC/services/local_reranker_server.py" > "$LOG_DIR/reranker.log" 2>&1 &
# Sparse encoder on port 8004 (lazy-load, no model resident at launch)
nohup "$VENV_PYTHON" "$SRC/services/local_sparse_server.py" > "$LOG_DIR/sparse.log" 2>&1 &
# Vision supervisor on port 8005 (lazy: starts llama-server only while a picture is read, no model at launch)
nohup "$VENV_PYTHON" "$SRC/services/local_vision_server.py" > "$LOG_DIR/vision.log" 2>&1 &
nohup "$VENV_PYTHON" "$SRC/services/hardware_server.py" > "$LOG_DIR/hardware.log" 2>&1 &

# Chat LLM on port 8003 (model named in config)
if LLM_PATH=$("$VENV_PYTHON" "$HELPER" llm-path --models-dir "$GR/storage/models"); then
    echo "[INFO] Chat LLM Server ($(basename "$LLM_PATH")) をポート 8003 で起動しています..."
    LLM_ARGS=$("$VENV_PYTHON" "$HELPER" llm-args)
    # shellcheck disable=SC2086  # LLM_ARGS is fixed allow-listed flags from the helper
    nohup "$VENV_PYTHON" -m llama_cpp.server --model "$LLM_PATH" $LLM_ARGS --n_gpu_layers -1 \
        --port 8003 --host 127.0.0.1 > "$LOG_DIR/chat.log" 2>&1 &
    LLM_PID=$!
    # Bounded wait for port 8003; early exit only on the explicit failure text.
    for i in $(seq 1 30); do
        lsof -ti:8003 > /dev/null 2>&1 && break
        /usr/bin/grep -qi 'requires flash' "$LOG_DIR/chat.log" 2> /dev/null && break
        sleep 2
    done
    NEED_DEGRADE=0
    if ! lsof -ti:8003 > /dev/null 2>&1; then
        if /usr/bin/grep -qi 'requires flash' "$LOG_DIR/chat.log" 2> /dev/null || ! kill -0 "$LLM_PID" 2> /dev/null; then
            NEED_DEGRADE=1
        else
            echo "[INFO] Chat LLM still loading (slow cold start on low RAM); waiting up to 180 s more"
            for i in $(seq 1 90); do
                lsof -ti:8003 > /dev/null 2>&1 && break
                /usr/bin/grep -qi 'requires flash' "$LOG_DIR/chat.log" 2> /dev/null && break
                kill -0 "$LLM_PID" 2> /dev/null || break
                sleep 2
            done
            if lsof -ti:8003 > /dev/null 2>&1; then
                NEED_DEGRADE=0
            elif /usr/bin/grep -qi 'requires flash' "$LOG_DIR/chat.log" 2> /dev/null || ! kill -0 "$LLM_PID" 2> /dev/null; then
                NEED_DEGRADE=1
            else
                echo "[WARN] Chat LLM is still loading after the extended wait; leaving it running (not restarting). Check $LOG_DIR/chat.log"
            fi
        fi
    fi
    if [ "$NEED_DEGRADE" = "1" ]; then
        echo "[WARN] Chat LLM Server did not open port 8003 with quantized KV; retrying with f16 KV cache (same n_ctx)."
        echo "[WARN] degraded: f16 KV fallback" >> "$LOG_DIR/chat.log"
        kill "$LLM_PID" 2> /dev/null
        for p in $(lsof -ti:8003 2> /dev/null); do kill "$p" 2> /dev/null; done
        LLM_ARGS=$("$VENV_PYTHON" "$HELPER" llm-args --degrade)
        # shellcheck disable=SC2086
        nohup "$VENV_PYTHON" -m llama_cpp.server --model "$LLM_PATH" $LLM_ARGS --n_gpu_layers -1 \
            --port 8003 --host 127.0.0.1 >> "$LOG_DIR/chat.log" 2>&1 &
        LLM_PID=$!
        sleep 3
    fi
    if ! kill -0 "$LLM_PID" 2> /dev/null; then
        echo "[ERROR] Chat LLM Server の起動に失敗しました。ログ: $LOG_DIR/chat.log"
        tail -n 20 "$LOG_DIR/chat.log"
    fi
else
    echo "[ERROR] チャットモデルが見つかりません。モデルハブから再ダウンロードしてください。"
fi

COMPOSE_OK=1
if ! docker compose up -d >> "$LOG_DIR/docker.log" 2>&1; then
    COMPOSE_OK=0
    echo "[ERROR] docker compose up に失敗しました。ログ: $LOG_DIR/docker.log"
fi
if [ "$COMPOSE_OK" = "1" ]; then
    sleep 3
    docker exec georhizome-core pip3 install --break-system-packages PyMuPDF pymupdf4llm markitdown pytesseract >> "$LOG_DIR/docker.log" 2>&1 \
        || echo "[WARN] コンテナ内 OCR パッケージの導入に失敗しました。ログ: $LOG_DIR/docker.log"
    sleep 5
    "${GR_OPEN_CMD:-open}" http://localhost:3001 2> /dev/null || xdg-open http://localhost:3001 2> /dev/null
    echo "[SUCCESS] 全てのシステムが起動しました！"
fi
echo "------------------------------------------------------------"
echo "[NOTICE] ⚠️ 注意: 作業中はウィンドウを閉じないでください。"
echo "[NOTICE] 終了する場合はこの画面で「Enter」キーを押すか、ウィンドウを閉じてください。"
echo "============================================================"

if [ -n "$GR_STOP_FLAG" ]; then
    until [ -f "$GR/stop.flag" ]; do sleep 2; done
elif [ -z "$GR_UNATTENDED" ]; then
    read -r _ || true
fi
cleanup
exit 0
