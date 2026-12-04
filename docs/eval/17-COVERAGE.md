# Phase 17: Windows lifecycle coverage matrix (G1-G7)

Rule (D-05): an item counts as covered only when it names a CI job/step with a run id, or a numbered row in
`docs/WINDOWS-LIFECYCLE-CHECKLIST.md`. Run ids below are the green runs on `ci/windows-e2e` commit 2f41883 (after the 17-09 prompt fix): windows-cpu-e2e run 47251471982
(attempts 1 and 2 both green), docker-core-verify run 47251471876 (attempts 1 and 2 both green). Earlier 17-08 evidence on 5480357: 47020528366, 47020528299 (attempt 1 failed
the unchanged Japanese-ratio gate on model output variance, see Limits). windows-wsl2-spike run 47020528407.

| Gap | Coverage (sub-items separated by `;`) |
|---|---|
| G1 Docker check / compose pull / container | CI: windows-cpu-e2e "Installer user path: Docker absent / not running" (docker shim, exit 1 + JA message) run 47251471982 (attempts 1+2, commit 2f41883); CI: windows-cpu-e2e install step, shim log `compose pull` in .georhizome run 47251471982 (attempts 1+2, commit 2f41883); CI: docker-core-verify compose lifecycle (real `docker compose up -d` with installers/georhizome-compose.yml) run 47251471876 (attempts 1+2, commit 2f41883); Manual: real Docker Desktop missing / stopped / running checklist #2, #3, #11 |
| G2 Desktop shortcuts | CI: windows-cpu-e2e "Desktop shortcuts (.lnk readback)" TargetPath / WorkingDirectory / IconLocation / Description run 47251471982 (attempts 1+2, commit 2f41883); Manual: icon looks right and tooltip checklist #12, #13 |
| G3 Browser auto-open | CI: windows-cpu-e2e run_stack launch via shortcut target, GR_OPEN_CMD recorder gets http://localhost:3001 once run 47251471982 (attempts 1+2, commit 2f41883); Manual: a real browser opens checklist #14 |
| G4 Close path | CI: X-close = hard kill of launcher cmd.exe (taskkill /F, no /T), ports 8000-8004 free + shim `compose down` + watchdog.log teardown run 47251471982 (attempts 1+2, commit 2f41883); real X: Manual checklist #23, #24, #25, #26; CI: stop.flag run 47251471982 (attempts 1+2, commit 2f41883) (keypress path simulated by stop.flag, not a keypress: `compose down` + watchdog `shutdown-done`); real Enter: Manual checklist #18, #19, #20; Manual: container does not auto-start after reboot (restart "no", D-01) checklist #30 |
| G5 Workspaces and chats persist | CI: docker-core-verify compose down/up with bind-mounted storage, persistence_check verify run 47251471876 (attempts 1+2, commit 2f41883); CI: windows-cpu-e2e native server/collector restart, persistence_check verify run 47251471982 (attempts 1+2, commit 2f41883); Manual: history after Enter / X / update checklist #22, #27, #29 |
| G6 Container reaches host via host.docker.internal | CI: docker-core-verify E2E through the shipped host.docker.internal URLs, URLs/config only (CI-only host-network mapping, not Docker Desktop routing) run 47251471876 (attempts 1+2, commit 2f41883); CI: windows-wsl2-spike informational only, never a gate run 47020528407 (WSL install, dockerd, image pull, container start ok; Windows->container :3001 and container->Windows host both failed); Manual: Docker Desktop routing to host models checklist #17 |
| G7 Real-machine factors | Manual: RAM checklist #1; Manual: WSL 2 / Docker Desktop memory checklist #4, #5; Manual: ExecutionPolicy checklist #6; Manual: SmartScreen / Unblock-File checklist #7; Manual: AV / Defender checklist #8; Manual: proxy checklist #9; Manual: non-admin checklist #10 |

## Limits

- G6: docker-core-verify maps `host.docker.internal` to the Linux runner's loopback with a CI-only host-network
  override (`scripts/ci/compose-ci-override.yml`, `ports: !reset []`). It proves the shipped URLs/config reach
  the native services; it does not prove Docker Desktop routing on Windows (Manual checklist #17).
- G4: CI X-close is a hard kill of the launcher cmd.exe (taskkill /F, no /T); it approximates clicking X. The real
  window close is Manual checklist #23-#26. CI never pressed Enter; the keypress path is driven by stop.flag.
- G1: Docker is a CI-only `docker.exe` shim on the Windows runner (it records calls); the Linux container never
  runs on the Windows runner. Real Docker Desktop states are Manual checklist #2, #3, #11.
- WSL2 spike (run 47020528407, informational, continue-on-error): `wsl --install` Ubuntu, dockerd 29.1.3, image
  pull and `docker run` succeeded, but Windows -> container :3001 ("Unable to connect") and container -> Windows
  host gateway (curl timeout) both failed, and `docker ps` listed no running container. Not a substitute for
  Docker Desktop; no gate depends on it.
- Model output variance: docker-core-verify run 47020528299 attempt 1 failed the Japanese-ratio gate (answer
  `「吾輩は猫である」（Page 1）`, ratio 0.438). The gate, fixture and question were not changed; the two
  following attempts on the same commit passed.
- 17-09 flake fix (commit 2f41883): the system directive now requires the quote plus 1-2 full sentences in the
  user's language and a same-language citation (（1ページ）, not "Page 1"); the Japanese grounding reminder asks
  for Japanese sentences and a Japanese citation. `llm.sampling` gained config-only `repeat_penalty` (1.1, the
  llama_cpp.server default made explicit) and `frequency_penalty` (0.0); temperature stays 0.3 (no evidence
  that it caused the bare-quote answers; llama_cpp.server has no `min_tokens` that skips thinking tokens).
  Green on 2f41883: docker-core-verify run 47251471876 attempts 1+2, windows-cpu-e2e run 47251471982 attempts 1+2.
  Lowest jaRatio after the fix was 0.714 (bare quote with Japanese citation `（1ページ）吾輩は猫である。`) versus
  0.412-0.438 before. A longer, structural reminder (2eb048e, e1e5ab2) made chat 4 draft the answer inside
  `<think>` and emit nothing (docker-core-verify 47233046347 attempt 2, 47238909426 attempt 2), so it was shortened.
  Gates, fixture, question and keyword are unchanged.
