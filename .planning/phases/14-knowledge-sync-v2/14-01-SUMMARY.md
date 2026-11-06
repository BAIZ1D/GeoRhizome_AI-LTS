---
phase: 14-knowledge-sync-v2
plan: 01
requirements: [KS-02, KS-03]
key-files:
  created:
    - georhizome-ai-source/server/utils/knowledgeSync/sparseStrip.js
    - georhizome-ai-source/server/__tests__/utils/knowledgeSync/sparseStrip.test.js
  modified:
    - georhizome-ai-source/server/utils/knowledgeSync/errors.js
    - georhizome-ai-source/server/endpoints/knowledgeSync.js
    - georhizome-ai-source/frontend/src/utils/knowledgeSyncErrors.js
    - georhizome-ai-source/frontend/src/locales/*/common.js
---

# Phase 14 Plan 01: Strip helper and KS_E_SPARSE_INTEGRITY Summary

Spike proved native `table.dropColumns(["sparse_idx","sparse_val"])` works on List<Uint16>/List<Float32> in LanceDB 0.15.0 (no streamed fallback needed); `stripSparseColumns(conn, slug)` ships with post-condition checks; `KS_E_SPARSE_INTEGRITY` is registered (422) with the `knowledgeSync.sparse.*` keys in all 25 locales.

## Commits
- d3866e2 feat(14-01): sparseStrip helper
- 7c61b0c feat(14-01): KS_E_SPARSE_INTEGRITY + i18n

## Findings for later plans
- Arrow accessor (RESEARCH A3): row objects from `query().toArray()` give `sparse_idx`/`sparse_val` as Arrow Vectors (not plain Arrays; `Array.isArray` false); use `Array.from(cell)`. NULL cells are `null`.
- Strip helper returns `{stripped:false}` for dense-only tables; throws plain Error on post-condition failure.

## Tests
- sparseStrip.test.js + i18n.keys.test.js: 61 pass; knowledgeSync + endpoints suites: 52 suites / 503 tests pass; eslint clean.
- `yarn translations:verify` fails at baseline (whole sections missing in many locales, unrelated to this plan).

## Deviations
None. Locale backfill done via a scratchpad node script (en values for non-ja locales) + prettier on locale files.

## Self-Check: PASSED
