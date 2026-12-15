# Phase 21 VLM spike (Qwen3-VL-2B-Instruct, CPU-only CI): metrics only

Numeric results only; no transcripts or document text (public repository).
Gates are locked in `scripts/ci/vision/gates.json` (D12) and enforced by `scripts/ci/vision/check_vision_gate.py`.

## Run

| Item | Value |
|---|---|
| Workflow | `vision-spike` run 48691350685, commit b9ca7c8, runner windows-2025 (4 vCPU, 16 GB, CPU-only) |
| llama.cpp | tag b12977 (pre-release flag; all upstream build tags are pre-release), win-cpu-x64, sha256 verified |
| Model | Qwen/Qwen3-VL-2B-Instruct-GGUF @ 52d6c8ffea26cc873ac5ad116f8631268d7eb503, sha256 verified |
| Server flags | `--mmproj --image-min-tokens --image-max-tokens --no-webui -np -t -c --repeat-penalty --presence-penalty --top-k --jinja --cache-ram` all present; `/v1/chat/completions` accepted `repeat_penalty`, `top_k`, `top_p` |
| Items | 7 text strips (soil p15/p17), 3 scanned spreads (dourokeikan p13-15, 2 tiles each), p14 flowchart, 2 native-text pages |
| Baseline | Tesseract 5.5.3 dual-PSM, shipped pipeline, computed once (tessdata_best pinned) and committed as `scripts/ci/vision/baseline_metrics.json` |
| Scanned CER | coverage CER (reference transcribes part of each page), same metric for VLM and baseline |

## Gate table (windows-2025 rows)

| variant | fully evaluated | CER reduction (>= 0.30) | out-of-ref (<= 0.05) | p95 s/image (<= 90) | peak RSS GB (<= 4.0) | loops (0) | native regressions (0) | PASS |
|---|---|---|---|---|---|---|---|---|
| Q8_0, img max 2048, greedy+rp1.05 | yes | 0.368 | 0.010 | 240.0 | 3.19 | 0 | 0 | no (p95) |
| Q4_K_M, img max 2048, greedy+rp1.05 | yes | 0.067 | 0.006 | 240.0 | 3.15 | 0 | 0 | no (CER, p95) |
| Q8_0, img max 1024, greedy+rp1.05 | yes | 0.338 | 0.009 | 446.4 | 3.09 | 0 | 0 | no (p95) |
| Q8_0, img max 2048, 4 bands | no (not_evaluated) | n/a | n/a | n/a | n/a | n/a | n/a | n/a |

`Expected truncation`: the 4-band variant was recorded `not_evaluated` by the wall budget (elapsed 106 min + estimate 42 min > 150 min); the sampling variants (presence penalty, model defaults) were removed from the grid beforehand (no loops observed).
Windows CPU is about 2x slower than ubuntu-latest on the same build (first strip 59.5 s vs 30.6 s).

## Per-call wall time (encode + decode, seconds, windows-2025)

| variant | class | calls | min | p95 | max |
|---|---|---|---|---|---|
| Q8_0 i2048 | text strip | 7 | 53.7 | 74.6 | 74.6 |
| Q8_0 i2048 | scanned tile | 6 | 192.6 | 240.0 (timeout cap) | 240.0 |
| Q8_0 i2048 | flowchart page | 1 | 240.0 (timeout) | 240.0 | 240.0 |
| Q4_K_M i2048 | text strip | 7 | 43.8 | 50.8 | 50.8 |
| Q4_K_M i2048 | scanned tile | 6 | 163.0 | 240.0 (timeout cap) | 240.0 |
| Q8_0 i1024 | text strip | 7 | 54.1 | 62.1 | 62.1 |
| Q8_0 i1024 | scanned tile | 6 | 102.5 | 446.4 | 446.4 |

No scanned tile met 90 s in any variant (fastest 102.5 s).

## Accuracy

| item class | Tesseract baseline CER | Q8_0 i2048 CER | Q4_K_M i2048 CER | Q8_0 i1024 CER |
|---|---|---|---|---|
| text strips (7), mean | 0.020 | 0.000 | 0.000 | 0.000 |
| doro13 spread (coverage) | 0.746 | 0.259 | 1.000 (both tiles timed out) | 0.339 |
| doro14 spread (coverage) | 0.771 | 0.669 (1 tile timed out) | 0.646 (1 tile timed out) | 0.662 |
| doro15 spread (coverage) | 0.666 | 0.543 | 0.524 | 0.539 |

## Flowchart edges (p14, informational, R2 best-effort, no gate)

| source | edge F1 strict | edge F1 lenient (label containment) |
|---|---|---|
| geometry (21-06, model-free) | 0.429 | 0.857 |
| VLM Q8_0 i2048 | 0.000 | 0.000 (call timed out) |
| VLM Q4_K_M i2048 | 0.000 | 0.071 |
| VLM Q8_0 i1024 | 0.000 | 0.000 |

## Fallback drills (D7)

| drill | result |
|---|---|
| kill llama-server mid-image | error detected in 4.2 s, Tesseract fallback returned 1096 chars, server dead: pass |
| malformed output (4 synthetic cases + undecodable image) | 4/4 detected, bad image rejected, native text retained: pass |

## Verification-threshold calibration (numeric, accepted outputs, Q8_0 i2048)

| class | off-charset ratio | chars per 100 px2 (accepted) | VLM/Tesseract length ratio |
|---|---|---|---|
| text strips | 0.000 | 0.112 to 0.125 | 0.96 to 1.00 |
| scanned tiles (joined) | 0.000 to 0.0006 | 0.043 to 0.078 | 0.90 to 1.56 accepted; 0.45 to 0.48 truncated (timed-out tile) |

## Other measurements

| Measure | Value |
|---|---|
| Peak RSS with `--cache-ram 0` and `cache_prompt: false` | 3.1 to 3.3 GB (without: 3.3 growing to 6.6 GB on ubuntu, first run) |
| Image tokens per call | strips 1117 to 1241 (floor 1024 forces upscale), tiles 2101 (cap 2048) / 1045 (cap 1024) |
| Raster images below `min_side_px=150` (16 on soil p15/p17) | 7 text strips upscaled to short side 150 and read exactly (CER 0.0), 9 glyph markers (longest side <= 64 px) skipped |

## Pipeline check (plan 21-10, windows-2025, shipped supervisor + collector pipeline, numbers only)

Run 49459939584 on `6aeb0ea` (workflow `vision-spike.yml`, job `pipeline`). Earlier runs 49447342158 (`dd847a6`) and 49452280371 (`370adf6`) failed on harness defects only (Windows CRLF stdout broke the page regex; edges section compared against vision-off text), fixed in `76349bd` and `6aeb0ea`.

| Check | Result |
|---|---|
| `GET :8005/health` before any request | 200, state `unloaded` |
| Scanned pages (3), vision on vs off | output equal, supervisor stayed `unloaded` (zero VLM requests), wall 129.6 s vs 129.5 s |
| Native pages p14/p20, vision-off text kept | min covered 1.0 (2 pages) |
| Flowchart edges section (p14) | present, 12 edges (also emitted with vision off: geometry only) |
| Picture strips (7), mean CER vision off vs on | 0.39784 vs 0.0 (reduction 1.0, gate 0.3), 7 accepted, 0 dropped |
| Fallback with supervisor stopped | output equal to vision off |
| Peak RSS / wall | 3250.6 MB / 23.9 min total |

### photo_max_chars calibration (4 generated photos)

| Measure | Value |
|---|---|
| Raw output chars per photo | 88, 65, 84, 200 (all verified with the limit relaxed) |
| Pipeline accepted chars | 113, 77, 87, 200 (4 of 4 accepted, 0 rejected) |
| Observed max x 1.5, rounded up to 50 | 300 (config `photo_max_chars` 400 -> 300, `photo_max_chars_calibrated: true`) |
