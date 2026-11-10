# Hybrid retrieval eval report (metrics only)

- config sha256: 29ca6d0a1beff8f4559704b28cb1beccdc4f30f5d12eef20fbe84681c9469ed1
- freeze sha256: 9f3f51633ad64496f44c014a3c2dad2184a886604a1aab12a240d47ba97225bb
- queries evaluated: 130
- bootstrap: B=10000, seed=15, percentile 2.5/97.5
- Decision applies to the 8 GB low tier, rerank pool = reranker.effective_candidate_count (15); medium-tier pool 30 not measured.
- Pilot (first 20 qids) is for SD/CI projection and harness bugs only; final numbers come from the full run.

## Arms

| arm | n | R@10 | R@30 | R@50 | nDCG@5 | nDCG@10 | MRR@10 | pool | judged@10 | p50 ms | p95 ms | fallback | peak RSS MB |
|:--|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| dense | 130 | 0.8033 | 0.9398 | 0.9557 | 0.6909 | 0.7351 | 0.8786 | 15 | 1.0000 | 47.5 | 115.5 | 0.0000 {} | 116 |
| sparse | 130 | 0.5494 | 0.7069 | 0.7594 | 0.4833 | 0.5178 | 0.6317 | 15 | 1.0000 | 68.0 | 100.0 | 0.0000 {} | 216 |
| rrf | 130 | 0.7597 | 0.9496 | 0.9861 | 0.6391 | 0.6979 | 0.8310 | 15 | 1.0000 | 110.5 | 191.0 | 0.0000 {} | 237 |
| dense_rerank | 130 | 0.6402 | 0.6531* | 0.6531* | 0.7997 | 0.8065 | 0.9077 | 15 | 0.9385 | 10593.0 | 14096.5 | 0.0000 {} | 630 |
| rrf_rerank | 130 | 0.6260 | 0.6399* | 0.6399* | 0.7937 | 0.7968 | 0.8971 | 15 | 0.9308 | 10788.0 | 13627.5 | 0.0000 {} | 187 |

* pool_limited: reranked arms can return at most pool_size results, so Recall@k with k > pool_size is a lower bound. Recall@30/50 are also lower bounds because only the top-10 per arm were labeled.

RSS is a per-stage figure (each rerank arm is its own stage invocation); non-rerank arms report eval-process RSS only.

## Paired deltas (rrf_rerank - dense_rerank)

| metric | mean delta | CI low | CI high |
|:--|---:|---:|---:|
| ndcg@10 | -0.0097 | -0.0325 | 0.0127 |
| recall@30 | -0.0132 | -0.0411 | 0.0139 |

Two metrics at 95% each, no multiplicity correction, per D-05.

## Decision

default_on: false

Reason: nDCG@10 lower bound -0.0325, Recall@30 lower bound -0.0411; both must be strictly > 0

## Run conditions

- Node v18.18.0, decisional: true, frozen set verified; config sha256 identical across 15-06 pooling, 15-08 pilot and 15-08 full run.
- Machine state: user answered "proceed as is"; starting swap 2672 of 4096 MB; heavy processes left running (Antigravity, claude, Sophos, iTerm2, Docker backend idle). Container georhizome-core stopped; LLM :8003 never started.
- Serial stages, one model service resident at a time: stage-a (:8000), stage-b (:8004), dense/sparse/rrf (no model service), dense_rerank and rrf_rerank (:8001, low tier, pool 15). Each arm is its own stage, so per-stage peak RSS = per-arm peak RSS; summed stage wall time 2793 s (approximation: includes service-independent driver overhead).
- Peak swap during the full run 3563 MB (limit 3896 MB); no breach. sparse.enabled false before and after.
- Fallbacks: 0 of 130 in every arm; RRF never degraded to dense.
- Pilot (first 20 qids) SD of per-query delta: nDCG@10 0.082, Recall@30 0.210 (projected 95% half-width at N=130: 0.014 / 0.036). Observed on full set: SD 0.131 / 0.159, CI half-width about 0.023 / 0.028. The pilot did not change the rule, constants or arms.
- Label spot-check agreement (blind second grader, 140 pairs): exact 0.836, within one grade 1.00.
- Multiplicity: two metrics at 95% each, no correction, per D-05.
- Outcome: hybrid.enabled remains false in both the repo tree and the installed tree; no config file changed.

## Legend

- R@10 / R@30 / R@50 = Recall@10 / Recall@30 / Recall@50 (graded labels, relevant = grade >= 1).
- nDCG@5 / nDCG@10 = graded nDCG at cutoff.
- MRR@10 = reciprocal rank of the first relevant chunk within the top 10.
- p50 / p95 = per-query retrieval latency in ms, warm-ups excluded.
- fallback = share of queries served by a fallback path, with reason histogram.
