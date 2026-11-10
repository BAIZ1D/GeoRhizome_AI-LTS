# Retrieval eval harness (phase 15)

Model-free tooling: metrics, paired bootstrap, D-05 decision rule, freeze/verify.
Eval data (queries, labels, doc text) lives only under a path segment named
`eval-data`, which is gitignored. Never commit it. Reports are metrics only.

## Test runners

- pytest: `~/.georhizome/source/.venv/bin/python3 -m pytest scripts/eval/tests services/tests`
  (needs pytest in the interpreter; if the installer venv lacks it, use any venv that has pytest, numpy, psutil)
- jest: `yarn --cwd georhizome-ai-source jest --runInBand <path>`
- node:test: `fnm exec --using=18.18.0 node --test scripts/eval/tests/`
- Node 18.18.0 is required for decisional runs (lancedb pin); other Node versions
  make the report NON-DECISIONAL and force `hybrid.enabled=false`.

## Command order

1. `freeze_eval_set.py validate --queries Q --labels L [--strict-count]`
2. `hybrid_eval_driver.js preflight | stage-a | stage-b | pool | run` (plan 15-04)
3. wrap each rerank arm run in `stage_sampler.py --name N --ports ... --out <eval-data>/stage-N.json -- <cmd>`
4. `freeze_eval_set.py spotcheck-sample`, `merge-spotcheck`, `freeze`, `verify --latest --eval-dir D`
5. `hybrid_eval_metrics.py pilot` then `report --runs D --labels L --out R`
6. `hybrid_eval_metrics.py check-decision --report R --config app_config.json [--config second]`
7. `freeze_eval_set.py leakcheck <tracked file> --eval-dir D` before committing any report
