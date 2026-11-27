
## Run: new

- llama-cpp-python: 0.3.19
- Queries: 20; candidates per query: 15
- Reranker /health: tier=low device=cpu precision=fp32 candidate_count=15
- Reranker selftest verdict: null
- Chat model: /Users/baizid_alhamid/.georhizome/storage/models/Q8_0-00001-of-00002.gguf
- Warm-up ms: embed=22588.756166000167 chat=876.0466670000824
- Embedder /health: dimension=768 device=cpu precision=fp32
- Sparse /health: loaded=True device=cpu precision=fp32 rss_mb=197.7
- Sparse warm-up ms: 14410.826916999667
- Embedder selftest verdict: null

| Service | Peak RSS MB |
|:--|---:|
| chat | 1246 |
| embedder | 1358 |
| reranker | 1523 |
| sparse | 602 |

- Swap start/end/peak MB: 1155.38 / 523.31 / 1155.38
- Swap growth MB: 0.0
- Cold rerank ms (first call, limit 60000): 29879.72737500013
- Warm rerank p95 ms (n=6, limit 23000): 24649.68804099999
- Warm sparse p95 ms (n=8, limit 5000): 2086.298125000212
- Script-side fallbacks (non-200/exception/over timeout): 14
- Node-log fallbacks: 5
- Total fallbacks: 19
- Wait-unload budget s: 1500

RSS return check (tolerance 150 MB above baseline; all unloaded: False):

| Service | Baseline RSS MB | After-idle RSS MB |
|:--|---:|---:|
| chat | 1246 | 615 |
| embedder | 52 | 23 |
| hardware | - | - |
| reranker | 198 | 25 |
| sparse | 53 | 24 |
- RSS return failures: services still loaded after wait budget

Gate verdict: FAIL (swap growth 0.0 MB, fallbacks 19) [embedder selftest verdict null; fallbacks 19; rss did not return to baseline after idle]

## Findings (2026-11-27, 8 GB M1 dev Mac, OrbStack VM stopped)

Run conditions: hybrid.enabled false, sparse.enabled false (repo and installed tree); services started with commits 9571fa1 (low-RAM Mac: embedder and reranker on CPU) and 77673f5 (`--logits_all False`). The Node server ran natively with the 127.0.0.1 overrides. 13 of 20 Node chat requests were sent before the run ended; all 13 returned HTTP 200.

- **Memory: within limits.** Swap growth 0 MB (limit 3072). Peak RSS: chat 1246, embedder 1358, reranker 1523, sparse 602 MB. The earlier panic (2026-11-27 09:19, kernel watchdog under swap pressure) was caused by llama_cpp.server defaulting to `logits_all=True`. That holds an n_ctx x n_vocab float32 array: 4.6 GB at n_ctx 8192 and 9.3 GB at 16384. Chat footprint for a 3.7k-token prompt went from 3115 MB to 626 MB after the fix.
- **Fallbacks 19: FAIL.** 14 came from the gate script and 5 from Node (`timeout after 23000ms`). The CPU fp32 reranker has a warm p95 of 24650 ms, above the 23000 ms warm timeout, while the gate script and the Node requests compete for the single inference slot. This matters for the deployment target: office laptops are Windows, 16 GB or more, with no GPU, so reranking runs on the CPU there too.
- **Embedder selftest null.** Expected on CPU: the fp16 parity selftest runs only on MPS. The gate reports it as a failure reason.
- **Unload check: FAIL.** The Node request driver was still sending requests during the wait-unload window and kept resetting the idle timers. After-idle RSS is below baseline for every service.

Thresholds were not changed. Follow-ups for the user to decide: CPU rerank latency against timeout_ms on the 16 GB CPU-only Windows target (to be measured on a Windows runner), a gate selftest rule for CPU devices, and keeping the driver inside the `--duration` window.
