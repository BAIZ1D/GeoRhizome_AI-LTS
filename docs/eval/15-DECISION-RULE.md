# Phase 15: pre-registered hybrid retrieval decision rule

This rule was committed before any full-set arm result was computed. It must not change after the pilot run or after the full run.

## Frozen evaluation set
- freeze_sha256: `9f3f51633ad64496f44c014a3c2dad2184a886604a1aab12a240d47ba97225bb` (directory `eval-data/frozen/9f3f51633ad6/`, local and gitignored; check it with `freeze_eval_set.py verify --latest`)
- Queries: 130 (ja 106, en 24).
  - ja: chunk_derived 42, paraphrase 32, colloquial 18, multi_chunk 14
  - en: chunk_derived 10, paraphrase 8, multi_chunk 4, colloquial 2
- Queries dropped for having no relevant chunk: 0
- Graded judgments: 2374 (3 truncated)
- Corpus: 1 document. It is a deterministic prefix slice of 850853 bytes (D-03 deviation, a user decision made for the 8 GB machine).
  - source sha256 `75e57048afe1bd348672d8327172649bcd1f81ed1e3b340826680f320b4aae92`
  - slice sha256 `beb160a10b8bdc703e6aacd5da415deadd5b6c1fd4b9a4fe1fc8e3c426aa2388`
  - chunk_count 483, chunk_size 1024, overlap 20, NFC
- Labels: Claude graded every pooled chunk at depth top-10 per arm (min(10, arm output)), reading 300-character excerpts with the metadata header removed.

## Spot-check (D-01)
- Who checked: an independent blind Claude grader with no access to the draft grades. This was not a human; the user asked for "check by yourself".
- Sample: 28 queries / 140 (query, chunk) pairs. The sampler stratified by lang x style with seed 15, and 6 weak queries flagged during labeling were forced into the sample.
- Agreement:

  - All: exact 0.836, within +-1 1.000
  - ja: exact 0.800, within +-1 1.000
  - en: exact 0.871, within +-1 1.000
  - chunk_derived: exact 0.836, within +-1 1.000
  - colloquial: exact 0.800, within +-1 1.000
  - multi_chunk: exact 0.880, within +-1 1.000
  - paraphrase: exact 0.833, within +-1 1.000

- Threshold: exact agreement >= 0.7. Below it, the affected styles would be re-graded and a second spot-check run. The threshold was met, so no re-grade was done. The spot-check grades override the draft grades for the sampled pairs.

## Tier
- The decision is made on the 8 GB low tier. The rerank pool is 15, taken from effective_candidate_count. The medium-tier pool of 30 is not measured.

## Arms
- Baseline: dense + rerank
- Candidate: RRF(dense, sparse) + rerank
- Diagnostic arms, not decisional: dense, sparse, rrf

## Rule (D-05)
- Let delta = candidate - baseline, computed per query and paired.
- hybrid.enabled becomes default-on if and only if BOTH of these paired-bootstrap 95% CI lower bounds are strictly > 0:
  - delta nDCG@10
  - delta Recall@30
- Otherwise hybrid.enabled stays false.
- Bootstrap settings:
  - BOOTSTRAP_B = 10000
  - seed = 15
  - percentile interval at 2.5 / 97.5
  - queries are resampled with replacement
- Relevance: grade >= 1 counts as relevant for Recall and MRR.
- nDCG gain = 2^grade - 1. Unjudged chunks count as grade 0.
- Judged coverage is reported for each arm.
- Recall@30 and Recall@50 are lower bounds, because labels only go to depth top-10 per arm.
- Reranked Recall@30 and Recall@50 are also limited by the pool: the rerank arm outputs at most 15 candidates before the min_reranker_score cut.
- Multiplicity: only the two metrics above decide. Every other metric and the per-language and per-style splits are descriptive only.

## Runtime requirement
- Any decisional run must use Node 18.18.0. A preflight check records it.

## Pilot protocol
- The pilot uses the first 20 qids in qid order.
- It is used only to:
  - estimate the per-query delta SD
  - project the CI half-width
  - catch harness bugs
- The rule does not change after the pilot.
