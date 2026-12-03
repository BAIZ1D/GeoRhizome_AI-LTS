# GeoRhizome AI Windows 実機チェックリスト / Windows real-machine checklist

対象: 社内の Windows ノート PC (メモリ 16 GB 以上、GPU なし、Docker Desktop 使用)。
Target: office Windows laptop (16 GB RAM or more, CPU only, Docker Desktop).

使い方: 上から順に実施し、各行の「合否 Pass/Fail」に ○ / × を、「証跡 Evidence」にスクリーンショットのファイル名やメモを記入してください。
How to use: work top to bottom. Mark each row ○ / × in "合否 Pass/Fail" and put a screenshot name or note in "証跡 Evidence".

CI で確認済みの項目と、この実機チェックでしか確認できない項目の対応は `docs/eval/17-COVERAGE.md` を参照してください。
For which items CI already covers and which only this checklist covers, see `docs/eval/17-COVERAGE.md`.

## A. 事前確認 / Pre-flight

| # | 手順 (日本語) | Step (English) | 期待結果 / Expected | 合否 Pass/Fail | 証跡 Evidence |
|---|---|---|---|---|---|
| 1 | 「設定 > システム > バージョン情報」で実装 RAM が 16 GB 以上であることを確認する。 | Check Settings > System > About: installed RAM is 16 GB or more. | 16 GB 以上 / 16 GB or more | | |
| 2 | Docker Desktop がインストールされているか確認する。未インストールの場合、インストーラは「Docker Desktop がインストールされていません」と表示して終了する。インストールには管理者権限が必要なので IT 部門に依頼する。 | Check that Docker Desktop is installed. If it is not, the installer stops with "Docker Desktop がインストールされていません". Installing it needs admin rights: ask IT. | メッセージが表示され、何も変更されずに終了する / Message shown, installer exits without changes | | |
| 3 | Docker Desktop を起動せずにインストーラを実行する。「Docker Desktop が起動していません」と表示されることを確認し、その後 Docker Desktop を起動する (タスクバーのクジラのアイコンが静止するまで待つ)。 | Run the installer while Docker Desktop is not started. Confirm "Docker Desktop が起動していません", then start Docker Desktop and wait until the whale icon stops animating. | メッセージ表示後に終了 / Message shown, installer exits | | |
| 4 | PowerShell で `wsl --status` を実行し、WSL 2 が有効であることを確認する。無効の場合は `wsl --install` (管理者権限 + 再起動が必要) を IT 部門に依頼する。 | Run `wsl --status` in PowerShell and confirm WSL 2 is enabled. If not, ask IT to run `wsl --install` (needs admin and a reboot). | WSL 2 が既定 / WSL 2 is the default | | |
| 5 | Docker Desktop のメモリ割り当て (WSL の場合は `%USERPROFILE%\.wslconfig` の `memory=`) を確認する。16 GB の PC では 4〜6 GB を目安にし、残りをネイティブの AI モデルに残す。 | Check Docker Desktop's memory share (for WSL: `memory=` in `%USERPROFILE%\.wslconfig`). On a 16 GB PC aim for 4-6 GB and leave the rest for the native AI models. | 6 GB 以下 / 6 GB or less | | |
| 6 | 実行ポリシー (ExecutionPolicy): インストーラは `powershell -NoProfile -ExecutionPolicy Bypass -File .\install.ps1` で実行する。このプロセスだけに適用され、管理者権限は不要。PC 全体の設定は変更しない (Unrestricted にしない)。グループポリシーで AllSigned が強制されている場合は IT 部門に相談する。 | ExecutionPolicy: run the installer with `powershell -NoProfile -ExecutionPolicy Bypass -File .\install.ps1`. This applies to this process only and needs no admin rights. Do not change the machine-wide policy (never Unrestricted). If Group Policy enforces AllSigned, contact IT. | インストーラが起動する / Installer starts | | |
| 7 | SmartScreen / インターネットから取得したファイルの警告: ダウンロードした `install.ps1` や zip を右クリック > プロパティ > 「許可する」にチェック、または `Unblock-File .\install.ps1` を実行する。「Windows によって PC が保護されました」と出た場合は「詳細情報 > 実行」を選ぶ。 | SmartScreen / Mark-of-the-Web: right-click the downloaded `install.ps1` or zip > Properties > tick "Unblock", or run `Unblock-File .\install.ps1`. If "Windows protected your PC" appears, choose "More info > Run anyway". | 警告なしで実行できる / Runs without the warning | | |
| 8 | ウイルス対策 (Microsoft Defender など) がインストール中にファイルを隔離しないか確認する。隔離された場合 (llama_cpp の DLL など) は、保護の履歴を IT 部門に共有する。python.exe のファイアウォール確認が出た場合は「プライベート ネットワーク」のみ許可する。 | Check that antivirus (Microsoft Defender etc.) does not quarantine files during install. If it does (e.g. llama_cpp DLLs), share the protection history with IT. If a firewall prompt for python.exe appears, allow private networks only. | 隔離なし / Nothing quarantined | | |
| 9 | プロキシ環境の場合: pip、Hugging Face のダウンロード、`docker compose pull` (Docker Desktop の「Resources > Proxies」は別設定)、GitHub からのダウンロードがプロキシを通ることを確認する。 | Behind a proxy: confirm pip, Hugging Face downloads, `docker compose pull` (Docker Desktop has its own Resources > Proxies setting) and GitHub downloads all go through the proxy. | すべてのダウンロードが成功 / All downloads succeed | | |
| 10 | 管理者ではない一般ユーザーでインストールする。インストーラは `%USERPROFILE%` 配下 (Tesseract は `%LOCALAPPDATA%\Programs\Tesseract-OCR`) にのみ書き込む。 | Install as a normal (non-admin) user. The installer writes only under `%USERPROFILE%` (Tesseract under `%LOCALAPPDATA%\Programs\Tesseract-OCR`). | UAC の確認が出ない / No UAC prompt | | |

## B. インストール / Install

| # | 手順 (日本語) | Step (English) | 期待結果 / Expected | 合否 Pass/Fail | 証跡 Evidence |
|---|---|---|---|---|---|
| 11 | Docker Desktop を起動した状態で #6 のコマンドでインストールする (初回は 20〜40 分程度)。 | With Docker Desktop running, install with the command from #6 (first run takes about 20-40 minutes). | 「GeoRhizome AI のインストールが正常に完了しました。」/ Success message | | |
| 12 | デスクトップに「GeoRhizome AI」(GeoRhizome AI.lnk) と「Update GeoRhizome AI」(Update GeoRhizome AI.lnk) の 2 つのショートカットがあり、どちらも GeoRhizome のアイコンで表示されることを確認する。 | Check the desktop has two shortcuts, "GeoRhizome AI" (GeoRhizome AI.lnk) and "Update GeoRhizome AI" (Update GeoRhizome AI.lnk), both with the GeoRhizome icon. | 2 つともアイコン付き / Both with icon | | |
| 13 | ショートカットにマウスを重ね、説明 (「GeoRhizome AI を起動します」/「GeoRhizome AI を更新します」) が表示されることを確認する。 | Hover each shortcut and check the tooltip ("GeoRhizome AI を起動します" / "GeoRhizome AI を更新します"). | 説明が表示される / Tooltip shown | | |

## C. 起動と利用 / Launch and use

| # | 手順 (日本語) | Step (English) | 期待結果 / Expected | 合否 Pass/Fail | 証跡 Evidence |
|---|---|---|---|---|---|
| 14 | 「GeoRhizome AI」をダブルクリックする。黒いウィンドウに「システムが起動しました」と表示され、ブラウザで http://localhost:3001 が自動的に開く。 | Double-click "GeoRhizome AI". The black window shows "システムが起動しました" and the browser opens http://localhost:3001 by itself. | ブラウザが 1 回だけ開く / Browser opens once | | |
| 15 | ワークスペースを新規作成する (例: 「テスト」)。 | Create a new workspace (e.g. "テスト"). | 作成できる / Created | | |
| 16 | 日本語のスキャン PDF をアップロードし、埋め込みが完了するまで待つ。 | Upload a Japanese scanned PDF and wait until embedding finishes. | エラーなく完了 / Completes without error | | |
| 17 | PDF の内容について日本語で質問する。日本語で、出典付きの回答が返ることを確認する。これでコンテナから host.docker.internal 経由でホスト上のモデル (:8000〜:8004) に届いていることも確認できる。 | Ask a question about the PDF in Japanese. Check the answer is in Japanese and cites sources. This also proves the container reaches the host models (:8000-:8004) through host.docker.internal. | 日本語の回答 + 出典 / Japanese answer with sources | | |

## D. Enter キーで終了 / Close with Enter

| # | 手順 (日本語) | Step (English) | 期待結果 / Expected | 合否 Pass/Fail | 証跡 Evidence |
|---|---|---|---|---|---|
| 18 | 黒いウィンドウで Enter キーを押す。 | Press Enter in the black window. | 「システムのシャットダウンが完了しました。」/ Shutdown message | | |
| 19 | タスク マネージャーの「詳細」タブで python.exe が残っていないことを確認する。 | In Task Manager > Details, check no python.exe is left. | python.exe なし / No python.exe | | |
| 20 | Docker Desktop の「Containers」で georhizome-core が停止 (または一覧にない) ことを確認する。 | In Docker Desktop > Containers, check georhizome-core is stopped (or not listed). | 停止 / Stopped | | |

## E. 再起動して履歴を確認 / Relaunch and check history

| # | 手順 (日本語) | Step (English) | 期待結果 / Expected | 合否 Pass/Fail | 証跡 Evidence |
|---|---|---|---|---|---|
| 21 | もう一度「GeoRhizome AI」をダブルクリックする。 | Double-click "GeoRhizome AI" again. | ブラウザが開く / Browser opens | | |
| 22 | #15 のワークスペースと #17 のチャット履歴が残っていることを確認する。 | Check the workspace from #15 and the chat from #17 are still there. | 履歴が残っている / History present | | |

## F. ウィンドウの × で閉じる / Close with the window X

| # | 手順 (日本語) | Step (English) | 期待結果 / Expected | 合否 Pass/Fail | 証跡 Evidence |
|---|---|---|---|---|---|
| 23 | 黒いウィンドウ右上の × ボタンで閉じる (Enter は押さない)。 | Close the black window with its X button (do not press Enter). | ウィンドウが閉じる / Window closes | | |
| 24 | 1 分待ってから、タスク マネージャーで python.exe が残っていないことを確認する。 | Wait one minute, then check Task Manager has no python.exe left. | python.exe なし / No python.exe | | |
| 25 | Docker Desktop で georhizome-core が停止していることを確認する。 | Check in Docker Desktop that georhizome-core is stopped. | 停止 / Stopped | | |
| 26 | `%USERPROFILE%\.georhizome\logs\watchdog.log` を開き、最後に「teardown complete」と記録されていることを確認する。 | Open `%USERPROFILE%\.georhizome\logs\watchdog.log` and check the last entry says "teardown complete". | teardown complete | | |
| 27 | 再度起動し、#17 のチャット履歴が残っていることを確認する。 | Launch again and check the chat from #17 is still there. | 履歴が残っている / History present | | |

## G. 更新 / Update

| # | 手順 (日本語) | Step (English) | 期待結果 / Expected | 合否 Pass/Fail | 証跡 Evidence |
|---|---|---|---|---|---|
| 28 | GeoRhizome AI を Enter で終了してから「Update GeoRhizome AI」をダブルクリックする。 | Close GeoRhizome AI with Enter, then double-click "Update GeoRhizome AI". | 「アップデートが完了しました！」/ Update success message | | |
| 29 | 「GeoRhizome AI」で再起動し、チャットができ、#17 の履歴が残っていることを確認する。 | Relaunch with "GeoRhizome AI": chat works and the history from #17 is still there. | 動作 + 履歴あり / Works, history present | | |
| 30 | PC を再起動し、Docker Desktop が自動起動しても georhizome-core が勝手に起動しないことを確認する (GeoRhizome AI を起動したときだけ動く)。 | Reboot the PC. When Docker Desktop starts by itself, georhizome-core must not start (it runs only while GeoRhizome AI is open). | 停止のまま / Stays stopped | | |

## トラブルシューティング / Troubleshooting

| 症状 / Symptom | 対処 / What to do |
|---|---|
| 「Docker Desktop がインストールされていません」 | Docker Desktop をインストール (管理者権限、IT 部門) してから再実行する。 / Install Docker Desktop (admin, IT), then run the installer again. |
| 「Docker Desktop が起動していません」 | Docker Desktop を起動し、クジラのアイコンが静止してから再実行する。 / Start Docker Desktop, wait until the whale icon is steady, run again. |
| ブラウザが開かない / Browser does not open | 手動で http://localhost:3001 を開く。`%USERPROFILE%\.georhizome\logs\docker.log` を確認する。 / Open http://localhost:3001 by hand and check `logs\docker.log`. |
| 回答が返らない / No answer | `%USERPROFILE%\.georhizome\logs\chat.log`、`bge.log`、`reranker.log` を IT 部門に共有する。 / Share `logs\chat.log`, `bge.log`, `reranker.log` with IT. |
| × で閉じた後も python.exe が残る / python.exe left after X | `logs\watchdog.log` を共有する。GeoRhizome AI をもう一度起動して Enter で終了すると片付く。 / Share `logs\watchdog.log`. Launching GeoRhizome AI again and closing with Enter cleans up. |
