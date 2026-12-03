# Phase 16: Windows CPU-only end-to-end ("before" measurement)

Source: GitHub Actions `windows-cpu-e2e` run 46570713355 (commit f1ee96d), runner image
`windows-2025-vs2026` 20261123.321.1, runner 2.338.2, 16 GB RAM, no GPU. Generated section below is
the unedited output of `scripts/measure_memory_footprint.py`.

## Run 1 (before)

| Item | Value |
|---|---|
| Reranker | tier `medium`, device `cpu`, precision `fp32`, batch_size 8, candidate_count 30 (rerank_meta.json) |
| Reranker cold ms | 36,703 (limit `cold_timeout_ms` 60000) |
| Reranker warm p50 / p95 | **not measurable: n=0**. All 19 warm calls fell back (non-200 / exception / over `timeout_ms`) |
| Fallbacks | 19 script-side, 0 node-log, 19 total |
| `timeout_ms` | 23000. **Warm p95 exceeds `reranker.timeout_ms` (23000)**: every warm call missed it, so no warm sample completed inside the budget. This is the D-17 input for 16-15 |
| Detected RAM / swap growth limit | 16.0 GB / **6144 MB** (D-21) |
| Swap (psutil) start / peak / end | 2,539 / 3,864 / 3,836 MB (growth 1,325 MB) |
| Pagefile (CIM) start / end | 348 / 2,336 MB |
| Peak working set / private bytes | chat 766 / 760 MB; embedder 1,386 / 1,377 MB; reranker 1,898 / 1,882 MB; sparse 297 / 284 MB; hardware 16 / 13 MB |
| Idle unload | all services returned within 150 MB of baseline (reranker 226 MB, embedder 16 MB) |
| :8004 | :8004 running, unused (sparse/hybrid disabled) |
| `gate_verdict` | **FAIL** (swap growth 1324.8 MB; fallbacks 19) |
| Grounded Japanese answer | PASS: 9/9 requests 「吾輩は猫である。」とあるので、語り手は猫です。 jaRatio 0.792, 1 citation each |
| Chat end-to-end (informational) | cold 31,117 ms; warm p50 7,775 ms, p95 13,423 ms; upload + OCR + embed 44,109 ms |
| Install duration | install.ps1 4 min 6 s; node deps 5 min 0 s (model cache hit) |
| torch | 2.5.1+cpu (cp312, win_amd64) |
| Tesseract / tessdata | choco tesseract 5.5.3.20260724 (elevated CI runner; per-user UB-Mannheim 5.4.0 otherwise); tessdata_best jpn/jpn_vert @ e12c65a |
| llama-cpp-python | 0.3.19 (CPU wheel) |

### Update: thinking forced at the server (commit 58d22b5)

`llama_cpp.server` now starts with `--chat_format hf-tokenizer-config` and
`config/chat_templates/qwen3_thinking.tokenizer_config.json`, so the assistant turn opens with
`<think>`. `llm.sampling.temperature` was lowered from 0.6 to 0.3. Gates, fixture and question are unchanged.

| Run (windows-cpu-e2e 46592077689) | Grounded | `<think>` | Chat cold | Chat warm p50 / p95 | Upload + OCR + embed |
|---|---|---|---|---|---|
| attempt 1 | PASS 9/9 (「吾輩は猫である。」) | 9/9 | 28,858 ms | ~21,100 / 33,696 ms | 42,681 ms |
| attempt 2 | PASS 9/9 | 9/9 | 38,266 ms | ~27,600 / 36,728 ms | 48,389 ms |

Thinking costs chat latency: warm p95 rose from 13.4 s to 34–37 s. The reranker and memory figures above come from run 46570713355 and were not measured again.

Comparison baseline (15-09, 8 GB M1): warm p95 24,649.7 ms, 19 fallbacks ([15-MEM08-MEASUREMENT.md](15-MEM08-MEASUREMENT.md)).
Thresholds are unchanged; the latency decision belongs to plan 16-15.

## Run 2 (after D-17 override)

Source: `windows-cpu-e2e` run 47000267954 (commit e2aced4), same runner class (16 GB, no GPU).
Changes vs Run 1: D-17 CPU override for the medium tier (`cpu_overrides`: candidate_count 15, batch_size 4;
cuda/mps unchanged) and, by user decision (2026-12-03), `reranker.timeout_ms` 23000 -> 50000.
`cold_timeout_ms` 60000 and Node `wide_candidate_count` 30 unchanged.

| Item | Before (run 46570713355) | After (run 47000267954) |
|---|---|---|
| candidate_count / batch_size | 30 / 8 | 15 / 4 |
| `timeout_ms` | 23000 | 50000 |
| Reranker cold ms | 36,703 | 17,875 |
| Reranker warm p95 ms | not measurable (n=0, all 19 over 23000) | 18,468 (n=18) |
| Reranker warm p50 ms | not measurable | not reported by measure script |
| Fallbacks (script / node) | 19 / 0 | 0 / 0 |
| Peak reranker working set | 1,898 MB | 1,740 MB |
| Swap growth (limit 6144 MB) | 1,325 MB | 1,925 MB |
| Pagefile start / end | 348 / 2,336 MB | 2,034 / 2,399 MB |
| `gate_verdict` | FAIL | **PASS** |
| Chat cold / warm p50 / p95 (informational) | 31,117 / 7,775 / 13,423 ms (no forced thinking) | 29,664 / 21,157 / 28,258 ms (forced thinking) |
| Grounded answer | PASS | PASS (「吾輩は猫である。」, 1 citation) |

Verdict: warm p95 18,468 ms is below the new `timeout_ms` 50000 and also below the old 23000, with zero fallbacks.
Docker `docker-core-verify` 47000268172 passed (attempt 2; attempt 1 failed on the external `@vscode/ripgrep` 403 download flake).

### Open items
- Coworker-laptop Docker Desktop check that `host.docker.internal` reaches the native model services (deferred).

## Generated report (measure_memory_footprint.py)


### Run: new

- llama-cpp-python: 0.3.19
- Queries: 20; candidates per query: 30
- Reranker /health: tier=medium device=cpu precision=fp32 candidate_count=30
- Reranker selftest verdict: null
- Chat model: C:\Users\runneradmin\.georhizome\storage\models\Q8_0-00001-of-00002.gguf
- Warm-up ms: embed=2063.000000000102 chat=375.0
- Embedder /health: dimension=768 device=cpu precision=fp32
- Sparse /health: loaded=False device=cpu precision=fp32 rss_mb=17.0
- Sparse warm-up ms: 516.0000000000764
- Embedder selftest verdict: null

| Service | Peak working set MB | Peak private bytes MB |
|:--|---:|---:|
| chat | 766 | 760 |
| embedder | 1386 | 1377 |
| hardware | 16 | 13 |
| reranker | 1898 | 1882 |
| sparse | 297 | 284 |
- pagefile (CIM) start/end MB: 348.0 / 2336.0
- Detected RAM GB: 16.0; swap growth limit MB: 6144
:8004 running, unused (sparse/hybrid disabled)

- Swap start/end/peak MB: 2538.79296875 / 3835.98046875 / 3863.578125
- Swap growth MB: 1324.78515625
- Cold rerank ms (first call, limit 60000): 36702.99999999997
- Warm rerank p95 ms (n=0, limit 23000): None
- Warm sparse p95 ms (n=1, limit 5000): 61.99999999989814
- Script-side fallbacks (non-200/exception/over timeout): 19
- Node-log fallbacks: 0
- Total fallbacks: 19
- Driver overran --duration: False

Per-request snapshots (RSS MB per service, swap/pagefile MB):

| req_idx | phase | chat | embedder | hardware | reranker | sparse | swap MB |
|--:|:--|---:|---:|---:|---:|---:|---:|
| 0 | before | 766 | 1386 | 16 | 226 | 297 | 2359 |
| 0 | after | 763 | 1385 | 16 | 1862 | 296 | 2109 |
| 1 | before | 763 | 1385 | 16 | 1862 | 297 | 2108 |
| 1 | after | 763 | 1385 | 16 | 1845 | 297 | 2106 |
| 2 | before | 763 | 1385 | 16 | 1845 | 297 | 2106 |
| 2 | after | 763 | 1385 | 16 | 1840 | 297 | 2106 |
| 3 | before | 763 | 1385 | 16 | 1840 | 297 | 2106 |
| 3 | after | 763 | 1385 | 16 | 1848 | 297 | 2105 |
| 4 | before | 763 | 1385 | 16 | 1848 | 297 | 2105 |
| 4 | after | 763 | 1385 | 16 | 1857 | 297 | 2105 |
| 5 | before | 763 | 1385 | 16 | 1857 | 297 | 2105 |
| 5 | after | 763 | 1385 | 16 | 1842 | 297 | 2105 |
| 6 | before | 763 | 1385 | 16 | 1842 | 297 | 2105 |
| 6 | after | 748 | 1224 | 16 | 1692 | 273 | 2104 |
| 7 | before | 748 | 1224 | 16 | 1692 | 273 | 2104 |
| 7 | after | 727 | 1039 | 16 | 1629 | 250 | 2400 |
| 8 | before | 727 | 1039 | 16 | 1629 | 250 | 2400 |
| 8 | after | 712 | 868 | 16 | 1665 | 209 | 2548 |
| 9 | before | 712 | 868 | 16 | 1665 | 209 | 2548 |
| 9 | after | 701 | 767 | 16 | 1448 | 185 | 2943 |
| 10 | before | 701 | 767 | 16 | 1448 | 185 | 2943 |
| 10 | after | 687 | 646 | 16 | 1411 | 155 | 3111 |
| 11 | before | 687 | 646 | 16 | 1411 | 155 | 3112 |
| 11 | after | 672 | 231 | 16 | 1343 | 125 | 2560 |
| 12 | before | 672 | 231 | 16 | 1343 | 125 | 2560 |
| 12 | after | 662 | 230 | 16 | 1350 | 107 | 2559 |
| 13 | before | 662 | 230 | 16 | 1350 | 107 | 2559 |
| 13 | after | 652 | 230 | 16 | 1206 | 86 | 2559 |
| 14 | before | 652 | 230 | 16 | 1206 | 86 | 2559 |
| 14 | after | 647 | 230 | 16 | 1242 | 77 | 2558 |
| 15 | before | 647 | 230 | 16 | 1242 | 77 | 2558 |
| 15 | after | 640 | 229 | 16 | 1164 | 64 | 2729 |
| 16 | before | 640 | 229 | 16 | 1164 | 64 | 2729 |
| 16 | after | 636 | 229 | 16 | 1210 | 57 | 2728 |
| 17 | before | 636 | 229 | 16 | 1210 | 57 | 2728 |
| 17 | after | 630 | 220 | 16 | 1201 | 47 | 2728 |
| 18 | before | 630 | 220 | 16 | 1201 | 47 | 2728 |
| 18 | after | 629 | 199 | 16 | 1246 | 42 | 2728 |
| 19 | before | 629 | 199 | 16 | 1246 | 42 | 2728 |
| 19 | after | 629 | 167 | 16 | 1237 | 35 | 2727 |
- Wait-unload budget s: 1500

RSS return check (tolerance 150 MB above baseline; all unloaded: True):

| Service | Baseline RSS MB | After-idle RSS MB |
|:--|---:|---:|
| chat | 629 | 629 |
| embedder | 18 | 16 |
| hardware | 16 | 16 |
| reranker | 226 | 226 |
| sparse | 21 | 16 |

Gate verdict: FAIL (swap growth 1324.78515625 MB, fallbacks 19) [fallbacks 19]
