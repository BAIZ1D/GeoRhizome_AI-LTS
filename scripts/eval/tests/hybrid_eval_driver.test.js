"use strict";
const test = require("node:test");
const assert = require("node:assert");
const fs = require("fs");
const os = require("os");
const path = require("path");
const drv = require("../hybrid_eval_driver.js");

const TMP = fs.mkdtempSync(path.join(os.tmpdir(), "drv-"));
const EVAL = path.join(TMP, "eval-data", "run1");
const CFG = path.join(TMP, "cfg");
fs.mkdirSync(EVAL, { recursive: true });
fs.mkdirSync(CFG, { recursive: true });

const appConfig = {
  embedding: {
    model_name: "m",
    base_url: "http://emb/v1",
    api_key: "k",
    max_concurrent_chunks: 5,
  },
  reranker: {
    enabled: true,
    base_url: "http://rr/rerank",
    wide_candidate_count: 30,
    effective_candidate_count: 15,
    final_top_k: 10,
    min_reranker_score: -1.6,
    timeout_ms: 1,
    cold_timeout_ms: 2,
    idle_unload_minutes: 15,
    calibration: { device: "mps" },
  },
  sparse: {
    enabled: false,
    base_url: "http://sp/v1",
    port: 8004,
    max_input_chars: 1024,
    timeout_ms: 5000,
    cold_timeout_ms: 9000,
    idle_unload_minutes: 15,
  },
  hybrid: {
    enabled: false,
    rrf_k: 60,
    dense_top_n: 50,
    sparse_top_n: 50,
    leg_timeout_ms: 3000,
    sparse_query_timeout_ms: 3000,
  },
};
fs.writeFileSync(path.join(CFG, "app_config.json"), JSON.stringify(appConfig));

const queries = Array.from({ length: 3 }, (_, i) => ({
  qid: `q${i}`,
  lang: "ja",
  style: "chunk_derived",
  text: `text${i}`,
}));
const QFILE = path.join(EVAL, "queries.json");
fs.writeFileSync(QFILE, JSON.stringify(queries));

const rerankerClient = {
  resolveWideCount: (cfg, fl) =>
    Math.max(fl, cfg.effective_candidate_count || cfg.wide_candidate_count),
};
const base = (extra = {}) => ({
  evalDir: EVAL,
  configDir: CFG,
  queries: QFILE,
  workspace: "ws",
  ...extra,
});

function mkDeps(over = {}) {
  let t = 0;
  const writes = [];
  const realWrite = fs.writeFileSync;
  const fsProxy = {
    ...fs,
    writeFileSync: (f, d) => {
      writes.push(f);
      return realWrite(f, d);
    },
    mkdirSync: fs.mkdirSync,
    readFileSync: fs.readFileSync,
    existsSync: fs.existsSync,
  };
  return {
    fs: fsProxy,
    writes,
    now: () => (t += 5),
    rss: () => 1,
    nodeVersion: "v18.18.0",
    rerankerClient,
    timing: { rerankMs: 0 },
    verifyFrozen: async () => ({ ok: true }),
    fetch: async () => ({ ok: true, status: 200, json: async () => ({}) }),
    ...over,
  };
}

test("eval-dir without eval-data segment exits 2", async () => {
  const code = await drv.main(
    ["preflight", "--eval-dir", path.join(TMP, "other"), "--config-dir", CFG],
    mkDeps(),
  );
  assert.strictEqual(code, 2);
});

test("preflight aborts on candidate_count mismatch", async () => {
  const deps = mkDeps({
    fetch: async () => ({
      ok: true,
      json: async () => ({ candidate_count: 30 }),
    }),
  });
  await assert.rejects(drv.preflight(base(), deps), /candidate_count/);
});

test("preflight writes manifest, decisional only on 18.18.0, no config write", async () => {
  const deps = mkDeps({
    fetch: async () => ({
      ok: true,
      json: async () => ({ candidate_count: 15 }),
    }),
  });
  const m = await drv.preflight(base(), deps);
  assert.strictEqual(m.pool_size, 15);
  assert.strictEqual(m.decisional, true);
  assert.strictEqual(m.sparse_enabled_before, false);
  assert.ok(deps.writes.every((w) => w.startsWith(EVAL)));
  const m2 = await drv.preflight(base(), mkDeps({ nodeVersion: "v20.1.0" }));
  assert.strictEqual(m2.decisional, false);
});

test("stage-a batches <= 2, warm-up untimed, writes only in eval-dir", async () => {
  const sizes = [];
  const deps = mkDeps({
    fetch: async (url, opts) => {
      const input = JSON.parse(opts.body).input;
      sizes.push(input.length);
      return {
        ok: true,
        json: async () => ({ data: input.map(() => ({ embedding: [1, 2] })) }),
      };
    },
  });
  const r = await drv.stageA(base(), deps);
  assert.strictEqual(r.count, 3);
  assert.ok(Math.max(...sizes) <= 2);
  assert.strictEqual(sizes[0], 1); // warm-up
  const out = JSON.parse(
    fs.readFileSync(path.join(EVAL, "query_vectors.json")),
  );
  assert.deepStrictEqual(Object.keys(out.vectors), ["q0", "q1", "q2"]);
  assert.ok(deps.writes.every((w) => w.startsWith(EVAL)));
});

test("stage-b refuses when sparse health unreachable (no autostart)", async () => {
  let encoded = 0;
  const deps = mkDeps({
    fetch: async () => {
      throw new Error("fetch failed");
    },
    encodeQuery: async () => {
      encoded++;
      return { vec: null, reason: "x" };
    },
  });
  await assert.rejects(drv.stageB(base(), deps), /not reachable/);
  assert.strictEqual(encoded, 0);
});

test("stage-b encodes, blocks autostart hooks, records failures", async () => {
  let calls = 0;
  const autostart = { ensureHook: async () => true, other: 1 };
  const deps = mkDeps({
    autostart,
    encodeQuery: async (text) => {
      calls++;
      return text === "text1"
        ? { vec: null, reason: "sparse_timeout" }
        : { vec: { indices: [1], values: [0.5] }, reason: null };
    },
  });
  const r = await drv.stageB(base(), deps);
  assert.strictEqual(calls, 4); // warm-up + 3
  assert.strictEqual(r.failed, 1);
  assert.strictEqual(await autostart.ensureHook(), false);
  assert.strictEqual(autostart.other, 1);
});

// ---- stage C
function stageCSetup(provider) {
  const ids = Array.from({ length: 12 }, (_, i) => `id${i}`);
  fs.writeFileSync(
    path.join(EVAL, "chunks.json"),
    JSON.stringify(Object.fromEntries(ids.map((id) => [id, `ck_${id}`]))),
  );
  fs.writeFileSync(
    path.join(EVAL, "query_vectors.json"),
    JSON.stringify({
      vectors: { q0: [1], q1: [1], q2: [1] },
      ms: { q0: 1, q1: 1, q2: 1 },
    }),
  );
  fs.writeFileSync(
    path.join(EVAL, "query_sparse.json"),
    JSON.stringify({
      vectors: {
        q0: { indices: [1], values: [1] },
        q1: { indices: [1], values: [1] },
        q2: { indices: [1], values: [1] },
      },
      ms: { q0: 2, q1: 2, q2: 2 },
      failures: {},
    }),
  );
  const calls = [];
  const mk = (name) => async (p) => {
    calls.push({ name, p });
    return provider[name](p);
  };
  return {
    ids,
    calls,
    deps: mkDeps({
      getClient: async () => ({}),
      provider: {
        rerankedSimilarityResponse: mk("rerankedSimilarityResponse"),
        hybridSimilarityResponse: mk("hybridSimilarityResponse"),
      },
    }),
  };
}

const ids = Array.from({ length: 12 }, (_, i) => `id${i}`);
const goodProvider = {
  rerankedSimilarityResponse: async ({ evalOpts }) => {
    evalOpts.capture.denseIds = ids.slice(0, 12);
    evalOpts.capture.poolSize = 4;
    evalOpts.capture.path = "dense";
    if (!evalOpts.skipRerank) {
      evalOpts.capture.rerankedAll = ids
        .slice(0, 4)
        .map((id, i) => ({ id, score: 4 - i }));
      evalOpts.capture.reason = "ok";
    }
    return {};
  },
  hybridSimilarityResponse: async ({ evalOpts }) => {
    const c = evalOpts.capture;
    c.denseIds = ids.slice(0, 12);
    c.sparseIds = ids.slice().reverse();
    c.fusedAll = ids.map((id, i) => ({ id, rrf: 1 / (i + 1) }));
    c.poolSize = 4;
    if (evalOpts.skipRerank) {
      c.path = "hybrid_rrf";
      return { result: {} };
    }
    c.path = "hybrid_rerank";
    c.rerankedAll = ids.slice(0, 3).map((id, i) => ({ id, score: 3 - i }));
    return { result: {} };
  },
};

test("each arm maps to right method and skipRerank flags", async () => {
  const { deps, calls } = stageCSetup(goodProvider);
  const r = await drv.runArms(
    base({ arms: "dense,sparse,rrf,dense_rerank,rrf_rerank", limitQids: "1" }),
    deps,
    "run",
  );
  assert.deepStrictEqual(r.arms, drv.ARMS);
  const by = {};
  calls.forEach(({ name, p }) => {
    by[`${name}:${p.evalOpts.skipRerank}`] = true;
    assert.strictEqual(p.documents, undefined);
  });
  assert.deepStrictEqual(Object.keys(by).sort(), [
    "hybridSimilarityResponse:false",
    "hybridSimilarityResponse:true",
    "rerankedSimilarityResponse:false",
    "rerankedSimilarityResponse:true",
  ]);
  const sparseCall = calls.find((c) => c.name === "hybridSimilarityResponse");
  assert.deepStrictEqual(sparseCall.p.evalOpts.sparseQuery, {
    indices: [1],
    values: [1],
  });
  const denseCall = calls.find((c) => c.name === "rerankedSimilarityResponse");
  assert.strictEqual(denseCall.p.similarityThreshold, -Infinity);
});

test("run writes per-arm JSON with schema fields and chunk_keys", async () => {
  const { deps } = stageCSetup(goodProvider);
  await drv.runArms(base({ arms: "rrf_rerank" }), deps, "run");
  const recs = JSON.parse(
    fs.readFileSync(path.join(EVAL, "arm-rrf_rerank.json")),
  );
  assert.strictEqual(recs.length, 3);
  assert.deepStrictEqual(recs[0].ranked, ["ck_id0", "ck_id1", "ck_id2"]);
  for (const k of [
    "qid",
    "arm",
    "ranked",
    "scores",
    "pool_size",
    "ms",
    "path",
    "reason",
    "fallback",
  ])
    assert.ok(k in recs[0], k);
  assert.strictEqual(recs[0].pool_size, 4);
  assert.strictEqual(recs[0].fallback, false);
  assert.ok(deps.writes.every((w) => w.startsWith(EVAL)));
});

test("fallback flagged and retained (reranker down)", async () => {
  const p = {
    ...goodProvider,
    hybridSimilarityResponse: async ({ evalOpts }) => {
      const c = evalOpts.capture;
      c.fusedAll = ids.map((id, i) => ({ id, rrf: 1 / (i + 1) }));
      c.poolSize = 4;
      c.path = "hybrid_rrf";
      c.reason = "reranker_timeout";
      return { result: {} };
    },
    rerankedSimilarityResponse: async ({ evalOpts }) => {
      evalOpts.capture.denseIds = ids;
      evalOpts.capture.reason = "reranker_fallback";
      evalOpts.capture.poolSize = 4;
      return {};
    },
  };
  const { deps } = stageCSetup(p);
  await drv.runArms(base({ arms: "rrf_rerank,dense_rerank" }), deps, "run");
  const a = JSON.parse(fs.readFileSync(path.join(EVAL, "arm-rrf_rerank.json")));
  const b = JSON.parse(
    fs.readFileSync(path.join(EVAL, "arm-dense_rerank.json")),
  );
  assert.ok(a.every((r) => r.fallback && r.ranked.length === 4));
  assert.ok(b.every((r) => r.fallback && r.ranked.length === 4));
});

test("pool.json: top-10 union with min() on short outputs, deterministic", async () => {
  const short = {
    ...goodProvider,
    rerankedSimilarityResponse: async ({ evalOpts }) => {
      evalOpts.capture.denseIds = ids.slice(0, 3);
      evalOpts.capture.poolSize = 3;
      return {};
    },
  };
  const { deps } = stageCSetup(short);
  await drv.runArms(base({ arms: "dense,rrf" }), deps, "pool");
  const pool = JSON.parse(fs.readFileSync(path.join(EVAL, "pool.json")));
  // rrf top10 = id0..id9, dense top3 subset -> union 10
  assert.strictEqual(pool.q0.length, 10);
  assert.deepStrictEqual(pool.q0, pool.q0.slice().sort());
  const byArm = JSON.parse(
    fs.readFileSync(path.join(EVAL, "pool_by_arm.json")),
  );
  assert.strictEqual(byArm.dense.q0.length, 3);
  assert.strictEqual(drv.POOL_DEPTH, 10);
});

test("--arms subset runs only requested arms; unknown arm rejected", async () => {
  const { deps, calls } = stageCSetup(goodProvider);
  await drv.runArms(base({ arms: "dense" }), deps, "run");
  assert.ok(calls.every((c) => c.name === "rerankedSimilarityResponse"));
  assert.throws(() => drv.selectArms({ arms: "bogus" }), /unknown arm/);
});

test("out outside eval-dir is rejected", async () => {
  const { deps } = stageCSetup(goodProvider);
  await assert.rejects(
    drv.runArms(base({ arms: "dense", out: TMP }), deps, "run"),
    /inside/,
  );
});

test("run downgrades decisional manifest under non-18.18.0 node", async () => {
  const { deps } = stageCSetup(goodProvider);
  fs.writeFileSync(
    path.join(EVAL, "run-manifest.json"),
    JSON.stringify({ decisional: true }),
  );
  deps.nodeVersion = "v20.0.0";
  await drv.runArms(base({ arms: "dense" }), deps, "run");
  const m = JSON.parse(fs.readFileSync(path.join(EVAL, "run-manifest.json")));
  assert.strictEqual(m.decisional, false);
});

test.after(() => fs.rmSync(TMP, { recursive: true, force: true }));

test("loadChunkMap reads exporter format {chunk_key: {lancedb_id}}", () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "eval-data-"));
  fs.writeFileSync(
    path.join(dir, "chunks.json"),
    JSON.stringify({
      "a:b:0": { text: "x", lancedb_id: "uuid-1", has_sparse: true },
    }),
  );
  const m = drv.loadChunkMap({ fs }, dir);
  assert.strictEqual(m.get("uuid-1"), "a:b:0");
});

test("preflight --prefreeze skips frozen verify", async () => {
  const dir = path.join(
    fs.mkdtempSync(path.join(os.tmpdir(), "t-")),
    "eval-data",
  );
  fs.mkdirSync(dir);
  const cfgDir = path.join(dir, "cfg");
  fs.mkdirSync(cfgDir);
  fs.writeFileSync(
    path.join(cfgDir, "app_config.json"),
    JSON.stringify({
      reranker: { base_url: "http://x/rerank", final_top_k: 10 },
      sparse: { enabled: false },
      hybrid: { rrf_k: 60, dense_top_n: 50, sparse_top_n: 50 },
    }),
  );
  let called = false;
  const deps = {
    fs,
    nodeVersion: "v18.18.0",
    fetch: async () => {
      throw new Error("down");
    },
    rerankerClient: { resolveWideCount: () => 15 },
    verifyFrozen: async () => {
      called = true;
      return { ok: false, message: "none" };
    },
  };
  const m = await drv.preflight(
    { evalDir: dir, configDir: cfgDir, prefreeze: true },
    deps,
  );
  assert.strictEqual(called, false);
  assert.strictEqual(m.frozen_verified, "prefreeze");
});
