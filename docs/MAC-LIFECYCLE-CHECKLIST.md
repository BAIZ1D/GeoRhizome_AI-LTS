# macOS Lifecycle Checklist / macOS ライフサイクル確認チェックリスト

Dev laptop only (8 GB M1). Office deployment is Windows: see `docs/WINDOWS-LIFECYCLE-CHECKLIST.md`.
開発用ノート PC (8 GB M1) 専用です。社内配布は Windows のみです (`docs/WINDOWS-LIFECYCLE-CHECKLIST.md` を参照)。

Port check / ポート確認: `lsof -nP -iTCP:8000-8004 -sTCP:LISTEN` (expect empty / 空であること)
Container check / コンテナ確認: `docker ps` (no `georhizome-core` / `georhizome-core` が無いこと)
Logs / ログ: `~/.georhizome/logs/watchdog.log`, `~/.georhizome/shutdown.done`

## English

Only the default Qwen3-0.6B model. Do not run other heavy models; measure swap only.

| # | Step | Expected | Pass/Fail | Notes |
|---|------|----------|-----------|-------|
| 1 | `sysctl vm.swapusage` before install/launch | Record "used" value | | |
| 2 | Run `bash installers/install.sh` | Ends with [SUCCESS]; tessdata SHA256 + jpn/jpn_vert checks pass | | |
| 3 | Look at the Desktop | `GeoRhizome AI.app` and `Update GeoRhizome AI.app` show the GeoRhizome icon | | |
| 4 | Open `GeoRhizome AI.app` | Terminal opens; services start; localhost:3001 opens once in the browser | | |
| 5 | Send one chat, create a workspace, upload a small PDF | Answer arrives; workspace and document listed | | |
| 6 | `sysctl vm.swapusage` after the chat | Record "used" value | | |
| 7 | Press Enter in the launcher window | Shutdown message; shutdown.done exists; port check empty; docker ps has no georhizome-core | | |
| 8 | Relaunch, then close the window with Cmd-W (or the red X) | Same teardown as step 7; watchdog.log or launcher shows teardown | | |
| 9 | Relaunch, then quit Terminal with Cmd-Q | Same teardown as step 7 | | |
| 10 | Relaunch, then `kill -9 <launcher bash pid>` from another terminal | Within ~5 s watchdog.log shows "teardown complete"; port check empty; no georhizome-core | | |
| 11 | Relaunch | Chat history and workspace from step 5 are still there | | |
| 12 | Open `Update GeoRhizome AI.app` | Update ends with [SUCCESS]; next launch still works | | |

## 日本語

既定の Qwen3-0.6B モデルのみ使用します。他の重いモデルは実行せず、スワップのみ計測してください。

| # | 手順 | 期待結果 | 合否 | 備考 |
|---|------|----------|------|------|
| 1 | インストール・起動前に `sysctl vm.swapusage` を実行 | 「used」の値を記録する | | |
| 2 | `bash installers/install.sh` を実行 | [SUCCESS] で終了し、tessdata の SHA256 と jpn/jpn_vert の確認に合格する | | |
| 3 | デスクトップを確認 | `GeoRhizome AI.app` と `Update GeoRhizome AI.app` に GeoRhizome のアイコンが表示される | | |
| 4 | `GeoRhizome AI.app` を開く | ターミナルが開き、各サービスが起動し、ブラウザで localhost:3001 が一度だけ開く | | |
| 5 | チャットを一回送信し、ワークスペースを作成し、小さな PDF をアップロード | 回答が返り、ワークスペースと文書が一覧に表示される | | |
| 6 | チャット後に `sysctl vm.swapusage` を実行 | 「used」の値を記録する | | |
| 7 | 起動画面で Enter キーを押す | 終了メッセージが表示され、shutdown.done が作成され、ポート確認が空、docker ps に georhizome-core が無い | | |
| 8 | 再起動し、Cmd-W (または赤い×ボタン) でウィンドウを閉じる | 手順 7 と同じ終了処理が行われ、watchdog.log または画面に終了処理が記録される | | |
| 9 | 再起動し、Cmd-Q でターミナルを終了する | 手順 7 と同じ終了処理が行われる | | |
| 10 | 再起動し、別のターミナルから `kill -9 <起動シェルの PID>` を実行 | 約 5 秒以内に watchdog.log に「teardown complete」が記録され、ポート確認が空、georhizome-core が無い | | |
| 11 | 再起動する | 手順 5 のチャット履歴とワークスペースが残っている | | |
| 12 | `Update GeoRhizome AI.app` を開く | アップデートが [SUCCESS] で終了し、次回の起動も正常に動作する | | |
