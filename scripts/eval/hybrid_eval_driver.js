#!/usr/bin/env node
"use strict";
/**
 * Hybrid retrieval eval driver (phase 15, plan 15-04). CommonJS, Node 18.
 *
 * Commands: preflight | stage-a | stage-b | pool | run
 *   stage-a  embed queries (embedder only)          -> query_vectors.json
 *   stage-b  sparse-encode queries (sparse only)    -> query_sparse.json
 *   pool/run retrieval arms through the REAL LanceDb provider methods
 *            (rerankedSimilarityResponse / hybridSimilarityResponse) with the
 *            opt-in evalOpts seam. No RRF / sparse scan / rerank logic lives
 *            here. Output follows PER_QUERY_SCHEMA in hybrid_eval_metrics.py.
 *
 * Safety: all writes stay under a path containing an `eval-data` segment;
 * config is read once into memory and never written; sparse autostart is
 * disabled for the process; outputs carry qid + chunk_key only (no text).
 */
const fs = require("fs");
const path = require("path");
const crypto = require("crypto");
const childProcess = require("child_process");

const POOL_DEPTH = 10;
const EVAL_SEGMENT = "eval-data";
const DECISIONAL_NODE = "v18.18.0";
const ARMS = ["dense", "sparse", "rrf", "dense_rerank", "rrf_rerank"];
const HYBRID_RERANK_PATH = "hybrid_rerank";
const MAX_EMBED_BATCH = 2; // CLAUDE.md: local_bge_server batch_size=2, never raise

class ExitError extends Error {
  constructor(message, code = 1) {
    super(message);
    this.exitCode = code;
  }
}

// ----------------------------------------------------------------- helpers
function parseArgs(argv) {
  const out = { _: [] };
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (a.startsWith("--")) {
      const key = a.slice(2).replace(/-([a-z])/g, (_, c) => c.toUpperCase());
      const next = argv[i + 1];
      if (next === undefined || next.startsWith("--")) out[key] = true;
      else {
        out[key] = next;
        i++;
      }
    } else out._.push(a);
  }
  return out;
}

function requireEvalDir(dir) {
  if (!dir || typeof dir !== "string")
    throw new ExitError("--eval-dir is required", 2);
  const resolved = path.resolve(dir);
  if (!resolved.split(path.sep).includes(EVAL_SEGMENT))
    throw new ExitError(
      `--eval-dir must contain a path segment named ${EVAL_SEGMENT}`,
      2,
    );
  return resolved;
}

function insideDir(root, target) {
  const rel = path.relative(root, path.resolve(target));
  return rel === "" || (!rel.startsWith("..") && !path.isAbsolute(rel));
}

function makeWriter(evalDir, deps) {
  return (file, data) => {
    const target = path.resolve(evalDir, file);
    if (!insideDir(evalDir, target))
      throw new ExitError(`refusing to write outside eval-dir: ${file}`, 2);
    deps.fs.mkdirSync(path.dirname(target), { recursive: true });
    deps.fs.writeFileSync(target, JSON.stringify(data, null, 1) + "\n");
    return target;
  };
}

function readJson(deps, file) {
  return JSON.parse(deps.fs.readFileSync(file, "utf8"));
}

function isDecisional(version) {
  return version === DECISIONAL_NODE;
}

function selectArms(args) {
  if (!args.arms || args.arms === true) return ARMS.slice();
  const want = String(args.arms)
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean);
  const bad = want.filter((a) => !ARMS.includes(a));
  if (bad.length) throw new ExitError(`unknown arm(s): ${bad.join(",")}`, 2);
  return ARMS.filter((a) => want.includes(a));
}

function loadQueries(deps, file, limit) {
  if (!file || file === true) throw new ExitError("--queries is required", 2);
  const raw = readJson(deps, file);
  const list = Array.isArray(raw) ? raw : raw.queries;
  const sorted = list.slice().sort((a, b) => (a.qid < b.qid ? -1 : 1));
  const n = limit && limit !== true ? Number(limit) : 0;
  return n > 0 ? sorted.slice(0, n) : sorted;
}

// ------------------------------------------------------------- config load
function loadPinned(args, deps) {
  if (!args.configDir || args.configDir === true)
    throw new ExitError("--config-dir is required", 2);
  const file = path.join(args.configDir, "app_config.json");
  const text = deps.fs.readFileSync(file, "utf8");
  const cfg = JSON.parse(text);
  const sha256 = crypto.createHash("sha256").update(text).digest("hex");
  let active = null;
  const activeFile = path.join(args.configDir, "active_models.json");
  if (deps.fs.existsSync(activeFile)) active = readJson(deps, activeFile);
  return { cfg, sha256, file, active };
}

function buildRerankerCfg(cfg) {
  const r = cfg.reranker || {};
  const posOrU = (v) =>
    Number.isFinite(Number(v)) && v > 0 ? Number(v) : undefined;
  return {
    enabled: r.enabled !== false,
    base_url: r.base_url,
    wide_candidate_count: Number(r.wide_candidate_count),
    effective_candidate_count: posOrU(r.effective_candidate_count),
    final_top_k: Number(r.final_top_k),
    min_reranker_score: Number(r.min_reranker_score),
    timeout_ms: Number(r.timeout_ms),
    cold_timeout_ms: Number(r.cold_timeout_ms),
    idle_unload_minutes: Number(r.idle_unload_minutes),
  };
}

function buildHybridCfg(cfg) {
  const h = cfg.hybrid || {};
  for (const k of ["rrf_k", "dense_top_n", "sparse_top_n"])
    if (!Number.isFinite(Number(h[k])) || Number(h[k]) <= 0)
      throw new ExitError(`config hybrid.${k} missing or invalid`, 2);
  return {
    enabled: h.enabled === true,
    rrf_k: Number(h.rrf_k),
    dense_top_n: Number(h.dense_top_n),
    sparse_top_n: Number(h.sparse_top_n),
    leg_timeout_ms: Number(h.leg_timeout_ms),
    sparse_query_timeout_ms: Number(h.sparse_query_timeout_ms),
  };
}

function resolvedSettings(pinned, deps) {
  const rerankerCfg = buildRerankerCfg(pinned.cfg);
  const hybridCfg = buildHybridCfg(pinned.cfg);
  const poolSize = deps.rerankerClient.resolveWideCount(
    rerankerCfg,
    rerankerCfg.final_top_k,
  );
  const metricDepth = Math.max(hybridCfg.dense_top_n, hybridCfg.sparse_top_n);
  return { rerankerCfg, hybridCfg, poolSize, metricDepth };
}

function sparseBase(cfg) {
  return (process.env.SPARSE_BASE_PATH || cfg.sparse.base_url).replace(
    /\/+$/,
    "",
  );
}

// ---------------------------------------------------------------- preflight
async function preflight(args, deps) {
  const evalDir = requireEvalDir(args.evalDir);
  const write = makeWriter(evalDir, deps);
  const pinned = loadPinned(args, deps);
  const s = resolvedSettings(pinned, deps);

  let healthCount = null;
  const healthUrl = String(pinned.cfg.reranker.base_url).replace(
    /\/rerank\/?$/,
    "/health",
  );
  try {
    const res = await deps.fetch(healthUrl);
    if (res.ok) healthCount = (await res.json()).candidate_count ?? null;
  } catch {
    healthCount = null; // reranker not running during preflight is fine
  }
  if (healthCount !== null && Number(healthCount) !== s.poolSize)
    throw new ExitError(
      `reranker /health candidate_count ${healthCount} != config pool ${s.poolSize}`,
      3,
    );

  // --prefreeze: labeling/pooling pass before any frozen set exists (15-06)
  const prefreeze = args.prefreeze === true;
  const verify =
    deps.verifyFrozen && !prefreeze
      ? await deps.verifyFrozen(args, evalDir)
      : null;
  if (verify && verify.ok === false)
    throw new ExitError(`frozen set verify failed: ${verify.message}`, 4);

  const manifest = {
    decisional: isDecisional(deps.nodeVersion),
    frozen_verified: prefreeze ? "prefreeze" : verify ? verify.ok : null,
    node_version: deps.nodeVersion,
    config_sha256: pinned.sha256,
    pool_size: s.poolSize,
    metric_depth: s.metricDepth,
    tier: (pinned.cfg.reranker.calibration || {}).device || null,
    reranker_enabled: s.rerankerCfg.enabled,
    reranker_health_candidate_count: healthCount,
    sparse_enabled_before: pinned.cfg.sparse.enabled === true,
    hybrid: s.hybridCfg,
    final_top_k: s.rerankerCfg.final_top_k,
    min_reranker_score: s.rerankerCfg.min_reranker_score,
  };
  write("run-manifest.json", manifest);
  return manifest;
}

// ------------------------------------------------------------------ stage A
async function stageA(args, deps) {
  const evalDir = requireEvalDir(args.evalDir);
  const write = makeWriter(evalDir, deps);
  const pinned = loadPinned(args, deps);
  const queries = loadQueries(deps, args.queries, args.limitQids);
  const emb = pinned.cfg.embedding;
  const base = (process.env.EMBEDDING_BASE_PATH || emb.base_url).replace(
    /\/+$/,
    "",
  );
  const model =
    (pinned.active &&
      pinned.active.embedding &&
      pinned.active.embedding.model_id) ||
    emb.model_name;
  const batch = Math.max(
    1,
    Math.min(MAX_EMBED_BATCH, Number(emb.max_concurrent_chunks) || 1),
  );
  const call = async (inputs) => {
    const res = await deps.fetch(`${base}/embeddings`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Authorization: `Bearer ${emb.api_key || ""}`,
      },
      body: JSON.stringify({ model, input: inputs }),
    });
    if (!res.ok) throw new ExitError(`embedder HTTP ${res.status}`, 5);
    const data = (await res.json()).data || [];
    if (data.length !== inputs.length)
      throw new ExitError("embedder returned wrong vector count", 5);
    return data.map((d) => d.embedding);
  };
  if (queries.length) await call([queries[0].text]); // warm-up, untimed
  const vectors = {};
  const ms = {};
  for (let i = 0; i < queries.length; i += batch) {
    const slice = queries.slice(i, i + batch);
    const t0 = deps.now();
    const vecs = await call(slice.map((q) => q.text));
    const per = (deps.now() - t0) / slice.length;
    slice.forEach((q, j) => {
      vectors[q.qid] = vecs[j];
      ms[q.qid] = per;
    });
  }
  write("query_vectors.json", { model, batch_size: batch, vectors, ms });
  return { count: queries.length, batch };
}

// ------------------------------------------------------------------ stage B
function disableAutostart(deps) {
  const mod = deps.autostart;
  if (!mod) return;
  Object.keys(mod)
    .filter((k) => /^ensure/.test(k))
    .forEach((k) => {
      mod[k] = async () => false;
    });
}

async function stageB(args, deps) {
  const evalDir = requireEvalDir(args.evalDir);
  const write = makeWriter(evalDir, deps);
  const pinned = loadPinned(args, deps);
  const s = resolvedSettings(pinned, deps);
  const queries = loadQueries(deps, args.queries, args.limitQids);
  const sp = pinned.cfg.sparse;

  const healthUrl = `${sparseBase(pinned.cfg).replace(/\/v1$/, "")}/health`;
  let alive = false;
  try {
    const res = await deps.fetch(healthUrl);
    alive = !!res && res.status !== undefined;
  } catch {
    alive = false;
  }
  if (!alive)
    throw new ExitError(
      "sparse server not reachable; start it manually (autostart is blocked)",
      6,
    );
  disableAutostart(deps);

  const sparseCfg = {
    enabled: sp.enabled === true,
    port: sp.port,
    max_input_chars: sp.max_input_chars,
    timeout_ms: sp.timeout_ms,
    cold_timeout_ms: sp.cold_timeout_ms,
    idle_unload_minutes: sp.idle_unload_minutes,
  };
  if (queries.length)
    await deps.encodeQuery(queries[0].text, {
      cfg: sparseCfg,
      timeoutMs: sp.cold_timeout_ms,
    }); // warm-up, untimed
  const vectors = {};
  const ms = {};
  const failures = {};
  for (const q of queries) {
    const t0 = deps.now();
    const { vec, reason } = await deps.encodeQuery(q.text, {
      cfg: sparseCfg,
      timeoutMs: s.hybridCfg.sparse_query_timeout_ms,
    });
    ms[q.qid] = deps.now() - t0;
    if (vec) vectors[q.qid] = vec;
    else failures[q.qid] = reason || "sparse_unavailable";
  }
  write("query_sparse.json", { vectors, ms, failures });

  const manifestFile = path.join(evalDir, "run-manifest.json");
  if (deps.fs.existsSync(manifestFile)) {
    const after = JSON.parse(deps.fs.readFileSync(pinned.file, "utf8"));
    const manifest = readJson(deps, manifestFile);
    manifest.sparse_enabled_after = after.sparse.enabled === true;
    write("run-manifest.json", manifest);
  }
  return { count: queries.length, failed: Object.keys(failures).length };
}

// ------------------------------------------------------------------ stage C
function loadChunkMap(deps, evalDir) {
  const raw = readJson(deps, path.join(evalDir, "chunks.json"));
  const map = new Map();
  if (Array.isArray(raw))
    raw.forEach((c) => map.set(String(c.id), String(c.chunk_key)));
  else
    Object.keys(raw).forEach((k) => {
      const v = raw[k];
      // exporter format: {chunk_key: {text, lancedb_id, has_sparse}}
      if (v && typeof v === "object") map.set(String(v.lancedb_id), String(k));
      else map.set(String(k), String(v));
    });
  return map;
}

function toKeys(ids, chunkMap, counters) {
  const keys = [];
  ids.forEach((id) => {
    const k = chunkMap.get(String(id));
    if (k === undefined) counters.unmapped += 1;
    else keys.push(k);
  });
  return keys;
}

const idsOf = (list) =>
  (list || []).map((x) => (typeof x === "object" ? x.id : x));
const scoresOf = (list, field, n) =>
  (list || [])
    .slice(0, n)
    .map((x) => (typeof x === "object" ? x[field] : null));

/** Run one arm for one query through the real provider. */
async function runArmQuery({ arm, q, ctx, deps }) {
  const capture = {};
  const skipRerank = !arm.endsWith("_rerank");
  const evalOpts = {
    capture,
    metricDepth: ctx.metricDepth,
    skipRerank,
    rerankerCfg: ctx.rerankerCfg,
    hybridCfg: ctx.hybridCfg,
  };
  const dense = arm === "dense" || arm === "dense_rerank";
  if (!dense) evalOpts.sparseQuery = ctx.sparse.vectors[q.qid];
  const missingSparse = !dense && !evalOpts.sparseQuery;
  const base = {
    client: ctx.client,
    namespace: ctx.workspace,
    query: q.text,
    queryVector: ctx.embed.vectors[q.qid],
    topN: ctx.rerankerCfg.final_top_k,
    filterIdentifiers: [],
    evalOpts,
  };
  deps.timing.rerankMs = 0;
  const t0 = deps.now();
  let out = null;
  let error = null;
  try {
    if (missingSparse)
      throw Object.assign(new Error("x"), { reason: "sparse_vector_missing" });
    out = dense
      ? await deps.provider.rerankedSimilarityResponse({
          ...base,
          similarityThreshold: -Infinity,
        })
      : await deps.provider.hybridSimilarityResponse(base);
  } catch (e) {
    error = e;
  }
  const elapsed = deps.now() - t0;
  const rerankMs = deps.timing.rerankMs || 0;
  const rec = {
    qid: q.qid,
    arm,
    ranked: [],
    scores: [],
    pool_size: capture.poolSize || 0,
    ms: {
      embed:
        dense || arm === "rrf" || arm === "rrf_rerank"
          ? ctx.embed.ms[q.qid] || 0
          : 0,
      sparse: dense ? 0 : ctx.sparse.ms[q.qid] || 0,
      retrieve: Math.max(0, elapsed - rerankMs),
      rerank: rerankMs,
      total: 0,
    },
    path: capture.path || null,
    reason: capture.reason || null,
    fallback: false,
  };
  rec.ms.total = rec.ms.embed + rec.ms.sparse + rec.ms.retrieve + rec.ms.rerank;
  if (error) {
    rec.fallback = true;
    rec.reason = `error:${error.reason || error.message || "unknown"}`;
    return { rec, ids: [] };
  }
  if (out && out.fallback) {
    rec.fallback = true;
    rec.reason = out.fallback;
    return { rec, ids: [] };
  }

  let ids = [];
  let scores = [];
  const n = capture.poolSize || ctx.poolSize;
  if (arm === "dense") {
    ids = capture.denseIds || [];
  } else if (arm === "sparse") {
    ids = capture.sparseIds || [];
  } else if (arm === "rrf") {
    ids = idsOf(capture.fusedAll);
    scores = scoresOf(capture.fusedAll, "rrf", ids.length);
  } else if (arm === "dense_rerank") {
    if (capture.reason === "reranker_fallback") {
      rec.fallback = true;
      ids = (capture.denseIds || []).slice(0, n);
    } else {
      ids = idsOf(capture.rerankedAll);
      scores = scoresOf(capture.rerankedAll, "score", ids.length);
    }
  } else if (capture.path === HYBRID_RERANK_PATH) {
    ids = idsOf(capture.rerankedAll);
    scores = scoresOf(capture.rerankedAll, "score", ids.length);
  } else {
    rec.fallback = true;
    ids = idsOf(capture.fusedAll).slice(0, n);
    scores = scoresOf(capture.fusedAll, "rrf", ids.length);
  }
  rec.scores = scores;
  return { rec, ids };
}

async function runArms(args, deps, mode) {
  const evalDir = requireEvalDir(args.evalDir);
  const write = makeWriter(evalDir, deps);
  if (!args.workspace || args.workspace === true)
    throw new ExitError("--workspace is required", 2);
  const pinned = loadPinned(args, deps);
  const s = resolvedSettings(pinned, deps);
  const queries = loadQueries(deps, args.queries, args.limitQids);
  const arms = selectArms(args);
  const chunkMap = loadChunkMap(deps, evalDir);
  const needSparse = arms.some((a) => a !== "dense" && a !== "dense_rerank");
  const ctx = {
    workspace: args.workspace,
    client: await deps.getClient(),
    rerankerCfg: s.rerankerCfg,
    hybridCfg: s.hybridCfg,
    poolSize: s.poolSize,
    metricDepth: s.metricDepth,
    embed: readJson(deps, path.join(evalDir, "query_vectors.json")),
    sparse: needSparse
      ? readJson(deps, path.join(evalDir, "query_sparse.json"))
      : { vectors: {}, ms: {} },
  };
  const outDir = args.out && args.out !== true ? args.out : evalDir;
  if (!insideDir(evalDir, outDir))
    throw new ExitError("--out must be inside --eval-dir", 2);
  const relOut = path.relative(evalDir, outDir);
  const counters = { unmapped: 0 };
  const poolByArm = {};

  // warm-up rerank (untimed); cold starts are not hidden afterwards
  if (arms.some((a) => a.endsWith("_rerank")) && queries.length) {
    const warmArm = arms.find((a) => a.endsWith("_rerank"));
    await runArmQuery({ arm: warmArm, q: queries[0], ctx, deps });
  }

  for (const arm of arms) {
    const records = [];
    poolByArm[arm] = {};
    for (const q of queries) {
      const { rec, ids } = await runArmQuery({ arm, q, ctx, deps });
      rec.ranked = toKeys(ids, chunkMap, counters);
      if (rec.scores.length !== rec.ranked.length) rec.scores = [];
      records.push(rec);
      poolByArm[arm][q.qid] = rec.ranked.slice(0, POOL_DEPTH);
    }
    if (mode === "run") {
      write(path.join(relOut, `arm-${arm}.json`), records);
      write(path.join(relOut, `driver-rss-${arm}.json`), {
        arm,
        driver_rss_bytes: deps.rss(),
      });
    }
  }

  if (mode === "pool") {
    const pool = {};
    queries.forEach((q) => {
      const union = new Set();
      arms.forEach((a) => poolByArm[a][q.qid].forEach((k) => union.add(k)));
      pool[q.qid] = Array.from(union).sort();
    });
    write(path.join(relOut, "pool.json"), pool);
    write(path.join(relOut, "pool_by_arm.json"), poolByArm);
  }

  if (mode === "run") {
    const manifestFile = path.join(evalDir, "run-manifest.json");
    if (deps.fs.existsSync(manifestFile)) {
      const manifest = readJson(deps, manifestFile);
      if (manifest.decisional && !isDecisional(deps.nodeVersion)) {
        manifest.decisional = false;
        write("run-manifest.json", manifest);
      }
    }
  }
  return { arms, queries: queries.length, unmapped: counters.unmapped };
}

// -------------------------------------------------------------------- main
function realDeps(args) {
  if (args.storageDir && args.storageDir !== true)
    process.env.STORAGE_DIR = path.resolve(args.storageDir);
  if (args.configDir && args.configDir !== true)
    process.env.GEORHIZOME_CONFIG_DIR = path.resolve(args.configDir);
  const utils = path.resolve(
    __dirname,
    "../../georhizome-ai-source/server/utils",
  );
  const rerankerClient = require(path.join(utils, "rerankerClient"));
  const { encodeQuery } = require(path.join(utils, "hybrid/queryEncoder"));
  const autostart = require(path.join(utils, "sparse/autostart"));
  const timing = { rerankMs: 0 };
  const realRerank = rerankerClient.rerank;
  rerankerClient.rerank = async (params) => {
    const t0 = Date.now();
    try {
      return await realRerank(params);
    } finally {
      timing.rerankMs += Date.now() - t0;
    }
  };
  let provider = null;
  const getProvider = () => {
    if (!provider) {
      const { LanceDb } = require(path.join(utils, "vectorDbProviders/lance"));
      provider = new LanceDb();
    }
    return provider;
  };
  return {
    fs,
    fetch: (...a) => fetch(...a),
    now: () => Date.now(),
    rss: () => process.memoryUsage().rss,
    nodeVersion: process.version,
    rerankerClient,
    encodeQuery,
    autostart,
    timing,
    get provider() {
      return getProvider();
    },
    getClient: async () => (await getProvider().connect()).client,
    verifyFrozen: async (a, evalDir) => {
      const script = path.join(__dirname, "freeze_eval_set.py");
      const py = process.env.EVAL_PYTHON || "python3";
      const r = childProcess.spawnSync(
        py,
        [script, "verify", "--latest", "--eval-dir", evalDir],
        { encoding: "utf8" },
      );
      return {
        ok: r.status === 0,
        message: (r.stdout || r.stderr || "").trim(),
      };
    },
  };
}

async function main(argv, depsIn) {
  const args = parseArgs(argv);
  const cmd = args._[0];
  const cmds = {
    preflight,
    "stage-a": stageA,
    "stage-b": stageB,
    pool: (a, d) => runArms(a, d, "pool"),
    run: (a, d) => runArms(a, d, "run"),
  };
  if (!cmds[cmd]) {
    console.error(
      `usage: hybrid_eval_driver.js <${Object.keys(cmds).join("|")}> [options]`,
    );
    return 2;
  }
  try {
    requireEvalDir(args.evalDir);
    const deps = depsIn || realDeps(args);
    const result = await cmds[cmd](args, deps);
    console.log(JSON.stringify(result));
    return 0;
  } catch (e) {
    console.error(`[eval-driver] ${e.message}`);
    return e.exitCode || 1;
  }
}

module.exports = {
  POOL_DEPTH,
  ARMS,
  loadChunkMap,
  ExitError,
  parseArgs,
  requireEvalDir,
  isDecisional,
  selectArms,
  preflight,
  stageA,
  stageB,
  runArms,
  runArmQuery,
  main,
};

if (require.main === module) {
  main(process.argv.slice(2)).then((code) => process.exit(code));
}
