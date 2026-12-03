# Phase 17: Windows lifecycle coverage matrix (G1-G7)

Rule (D-05): an item counts as covered only when it names a CI job/step with a run id, or a numbered row in
`docs/WINDOWS-LIFECYCLE-CHECKLIST.md`. Run ids stay `PENDING` until plan 17-08 pushes and the runs finish.
Nothing below is claimed before that proof exists.

| Gap | Coverage (sub-items separated by `;`) |
|---|---|
| G1 Docker check / compose pull / container | CI: windows-cpu-e2e "Installer user path: Docker absent / not running" (docker shim, exit 1 + JA message) run PENDING; CI: windows-cpu-e2e install step, shim log `compose pull` in .georhizome run PENDING; CI: docker-core-verify compose lifecycle (real `docker compose up -d` with installers/georhizome-compose.yml) run PENDING; Manual: real Docker Desktop missing / stopped / running checklist #2, #3, #11 |
| G2 Desktop shortcuts | CI: windows-cpu-e2e "Desktop shortcuts (.lnk readback)" TargetPath / WorkingDirectory / IconLocation / Description run PENDING; Manual: icon looks right and tooltip checklist #12, #13 |
| G3 Browser auto-open | CI: windows-cpu-e2e run_stack launch via shortcut target, GR_OPEN_CMD recorder gets http://localhost:3001 once run PENDING; Manual: a real browser opens checklist #14 |
| G4 Close path | CI: X-close = hard kill of launcher cmd.exe (taskkill /F, no /T), ports 8000-8004 free + shim `compose down` + watchdog.log teardown run PENDING; real X: Manual checklist #23, #24, #25, #26; CI: keypress path simulated by stop.flag (not a keypress), `compose down` + watchdog `shutdown-done` run PENDING; real Enter: Manual checklist #18, #19, #20; Manual: container does not auto-start after reboot (restart "no", D-01) checklist #30 |
| G5 Workspaces and chats persist | CI: docker-core-verify compose down/up with bind-mounted storage, persistence_check verify run PENDING; CI: windows-cpu-e2e native server/collector restart, persistence_check verify run PENDING; Manual: history after Enter / X / update checklist #22, #27, #29 |
| G6 Container reaches host via host.docker.internal | CI: docker-core-verify E2E through the shipped host.docker.internal URLs, URLs/config only (CI-only host-network mapping, not Docker Desktop routing) run PENDING; CI: windows-wsl2-spike informational only, never a gate run PENDING; Manual: Docker Desktop routing to host models checklist #17 |
| G7 Real-machine factors | Manual: RAM checklist #1; Manual: WSL 2 / Docker Desktop memory checklist #4, #5; Manual: ExecutionPolicy checklist #6; Manual: SmartScreen / Unblock-File checklist #7; Manual: AV / Defender checklist #8; Manual: proxy checklist #9; Manual: non-admin checklist #10 |
