@echo off
setlocal
title GeoRhizome AI Enterprise Edition
chcp 65001 >nul
rem The chat model is resolved from config (active_models.json -> app_config.json llm) by georhizome_setup.py.
set "GR=%USERPROFILE%\.georhizome"
set "SRC=%GR%\source"
set "PY=%SRC%\.venv\Scripts\python.exe"
set "HELPER=%SRC%\installers\georhizome_setup.py"
set "LOGS=%GR%\logs"
if not exist "%LOGS%" mkdir "%LOGS%"
echo ============================================================
echo   GeoRhizome AI Enterprise Edition - 起動ツール
echo ============================================================
rem CI seams (unset for users): GR_UNATTENDED = no pause, GR_STOP_FLAG = stop.flag teardown,
rem GR_OPEN_CMD = browser-open recorder. GR_CI implies the narrow flags (no Linux engine on the runner).
if defined GR_CI (
    set "GR_UNATTENDED=1"
    set "GR_STOP_FLAG=1"
    set "GR_SKIP_IMAGE_PULL=1"
)
cd /d "%GR%"
set PYTHONIOENCODING=utf-8
rem Single instance + startup cleanup: stop a previous launcher (and its watchdog), then kill stale 8000-8005/8105 listeners.
rem Must run before the stale flags are cleared and before any service starts.
"%PY%" "%HELPER%" startup-cleanup --gr "%GR%"
if errorlevel 1 echo [WARN] 前回の起動の終了処理に失敗しました。
if defined GR_STOP_FLAG del /q "%GR%\stop.flag" >nul 2>&1
rem X-close watchdog (Windows only): a detached helper tears everything down if this window dies.
del /q "%GR%\shutdown.done" >nul 2>&1
start "" /b "%PY%" "%HELPER%" spawn-watchdog --gr "%GR%"

set "PATH=%SRC%\.venv\Lib\site-packages\torch\lib;%PATH%"
"%PY%" "%HELPER%" write-env --env "%SRC%\georhizome-ai-source\server\.env"
if errorlevel 1 echo [WARN] server\.env の生成に失敗しました。

echo [INFO] Starting Local Embedder (Port 8000)... log: %LOGS%\bge.log
start "" /b "%PY%" "%SRC%\services\local_bge_server.py" > "%LOGS%\bge.log" 2>&1
echo [INFO] Starting Local Reranker Server (Port 8001)... log: %LOGS%\reranker.log
start "" /b "%PY%" "%SRC%\services\local_reranker_server.py" > "%LOGS%\reranker.log" 2>&1
echo [INFO] Starting Local Sparse Server (Port 8004)... log: %LOGS%\sparse.log
start "" /b "%PY%" "%SRC%\services\local_sparse_server.py" > "%LOGS%\sparse.log" 2>&1
echo [INFO] Starting Local Vision Supervisor (Port 8005, lazy: no model at launch)... log: %LOGS%\vision.log
start "" /b "%PY%" "%SRC%\services\local_vision_server.py" > "%LOGS%\vision.log" 2>&1
echo [INFO] Starting Hardware ^& Model Hub Server (Port 8002)... log: %LOGS%\hardware.log
start "" /b "%PY%" "%SRC%\services\hardware_server.py" > "%LOGS%\hardware.log" 2>&1

set "LLM_PATH="
for /f "usebackq delims=" %%M in (`""%PY%" "%HELPER%" llm-path --models-dir "%GR%\storage\models""`) do set "LLM_PATH=%%M"
if not defined LLM_PATH goto llm_missing
if not exist "%LLM_PATH%" goto llm_missing
echo [INFO] Starting Local Chat LLM Server (Port 8003): %LLM_PATH%
set "LLM_DEGRADE="
type nul > "%LOGS%\chat.log"
:llm_launch
rem llm-args runs once normally and once with --degrade (llm-args --degrade) on fallback
set "LLM_ARGS="
for /f "delims=" %%A in ('""%PY%" "%HELPER%" llm-args %LLM_DEGRADE%"') do set "LLM_ARGS=%%A"
start "" /b "%PY%" -m llama_cpp.server --model "%LLM_PATH%" %LLM_ARGS% --n_gpu_layers -1 --port 8003 --host 127.0.0.1 >> "%LOGS%\chat.log" 2>&1
set /a TRIES=0
:wait_llm
ping -n 3 127.0.0.1 >nul
netstat -ano | findstr ":8003" | findstr "LISTENING" >nul
if not errorlevel 1 goto llm_ok
findstr /i /c:"requires flash" "%LOGS%\chat.log" >nul 2>&1
if not errorlevel 1 goto llm_failed
set /a TRIES+=1
if %TRIES% lss 30 goto wait_llm
:llm_failed
if defined LLM_DEGRADE goto llm_dead
findstr /i /c:"requires flash" "%LOGS%\chat.log" >nul 2>&1
if not errorlevel 1 goto llm_degrade
powershell -NoProfile -Command "if (Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*llama_cpp.server*' -and $_.ProcessId -ne $PID }) { exit 0 } else { exit 1 }" >nul 2>&1
if errorlevel 1 goto llm_degrade
echo [INFO] Chat LLM still loading (slow cold start on low RAM); waiting up to 180 s more
set /a TRIES=0
:wait_llm_slow
ping -n 3 127.0.0.1 >nul
netstat -ano | findstr ":8003" | findstr "LISTENING" >nul
if not errorlevel 1 goto llm_ok
findstr /i /c:"requires flash" "%LOGS%\chat.log" >nul 2>&1
if not errorlevel 1 goto llm_degrade
set /a TRIES+=1
if %TRIES% lss 90 goto wait_llm_slow
echo [WARN] Chat LLM is still loading after the extended wait; leaving it running (not restarting). Log: %LOGS%\chat.log
goto llm_done
:llm_degrade
echo [WARN] Chat LLM Server did not open port 8003 with quantized KV; retrying with f16 KV cache (same n_ctx).
echo [WARN] degraded: f16 KV fallback>>"%LOGS%\chat.log"
call :kill_port 8003
powershell -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*llama_cpp.server*' -and $_.ProcessId -ne $PID } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }" >nul 2>&1
set "LLM_DEGRADE=--degrade"
goto llm_launch
:llm_dead
echo [ERROR] Chat LLM Server が起動していません。ログ: %LOGS%\chat.log
powershell -NoProfile -Command "Get-Content -Tail 20 '%LOGS%\chat.log'"
goto llm_done
:llm_missing
echo [ERROR] チャットモデルが見つかりません (%LLM_PATH%)。モデルハブから再ダウンロードしてください。
goto llm_done
:llm_ok
echo [SUCCESS] Chat LLM Server が起動しました。
:llm_done

if not defined GR_CI docker compose up -d >> "%LOGS%\docker.log" 2>&1
if not defined GR_CI if errorlevel 1 echo [ERROR] docker compose up に失敗しました。ログ: %LOGS%\docker.log
if defined GR_CI goto pip_done
set /a PIPTRIES=0
:retry_pip
if not defined GR_CI docker exec georhizome-core pip3 install --break-system-packages PyMuPDF pymupdf4llm markitdown pytesseract >> "%LOGS%\docker.log" 2>&1
if not errorlevel 1 goto pip_done
set /a PIPTRIES+=1
if %PIPTRIES% geq 30 (
    echo [WARN] コンテナ内 OCR パッケージの導入に失敗しました。ログ: %LOGS%\docker.log
    goto pip_done
)
ping -n 3 127.0.0.1 >nul
goto retry_pip
:pip_done

echo [SUCCESS] システムが起動しました！ブラウザを開きます...
if defined GR_CI if not defined GR_OPEN_CMD goto browser_done
if defined GR_OPEN_CMD (call "%GR_OPEN_CMD%" "http://localhost:3001") else (start "" "http://localhost:3001")
:browser_done
echo ------------------------------------------------------------
echo [NOTICE] ⚠️ 注意: 終了する場合はこの画面で「Enter」キーを押してください。
if not defined GR_UNATTENDED pause >nul
if not defined GR_STOP_FLAG goto shutdown
rem GR_STOP_FLAG: shutdown is triggered by a stop-flag file so a harness can drive the real teardown
:wait_stop
if exist "%GR%\stop.flag" goto stop_flag_seen
ping -n 3 127.0.0.1 >nul
goto wait_stop
:stop_flag_seen
del /q "%GR%\stop.flag" >nul 2>&1
:shutdown
echo [INFO] GeoRhizome AI をシャットダウンしています...
if not defined GR_CI docker compose down >> "%LOGS%\docker.log" 2>&1
for %%P in (8000 8001 8002 8003 8004 8005) do call :kill_port %%P
rem Vision supervisor's llama-server child (vision.port + vision.internal_port_offset)
call :kill_port 8105
rem Tell the watchdog the normal teardown ran (it exits without a second teardown).
echo.>"%GR%\shutdown.done"
echo [SUCCESS] システムのシャットダウンが完了しました。
ping -n 4 127.0.0.1 >nul
exit /b 0

:kill_port
for /f "tokens=5" %%K in ('netstat -ano ^| findstr /r /c:":%~1 .*LISTENING"') do taskkill /F /T /PID %%K >nul 2>&1
exit /b 0
