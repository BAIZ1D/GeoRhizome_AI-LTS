/* eslint-env jest */
const fs = require("fs");
const os = require("os");
const path = require("path");
const lancedb = require("@lancedb/lancedb");
jest.mock("../../../utils/knowledgeSync/sparseBuild", () => ({
  ...jest.requireActual("../../../utils/knowledgeSync/sparseBuild"),
  readBuild: jest.fn(async () => global.__priorBuild || null),
  writeBuild: jest.fn(async () => {}),
}));
const sparseBuild = require("../../../utils/knowledgeSync/sparseBuild");
const fake = require("../../__testhelpers__/fakeSparseServer");
const locks = require("../../../utils/knowledgeSync/locks");
const {
  startRebuild,
  getJob,
  countOversized,
  stripHeader,
  _resetForTests,
} = require("../../../utils/sparse/rebuild");
const { buildTypedTable } = require("../../../utils/sparse/schema");
const client = require("../../../utils/sparse/client");

const cfg = {
  enabled: true,
  port: 8004,
  max_input_chars: 1024,
  max_inputs_per_request: 16,
  timeout_ms: 5000,
  cold_timeout_ms: 233000,
  rebuild_page_size: 100,
  rebuild_max_inputs_per_request: 4,
  rebuild_timeout_ms: 30000,
};
const HDR = "<document_metadata>\ntitle: T\n</document_metadata>\n\n";
const body = (i) => `body-${i}`;
const legacyRow = (i, text = HDR + body(i)) => ({
  id: `id${i}`,
  vector: [0.1 * i, 0.2, 0.3, 0.4],
  text,
  content_hash: `h${i}`,
  source_filename: `f${i % 3}.pdf`,
  page_reference: i,
});

let tmp, db;
beforeEach(async () => {
  tmp = fs.mkdtempSync(path.join(os.tmpdir(), "sparse-rb-"));
  db = await lancedb.connect(tmp);
  _resetForTests();
  locks._resetForTests();
  global.__priorBuild = null;
  sparseBuild.readBuild.mockClear();
  sparseBuild.writeBuild.mockClear();
});
afterEach(() => fs.rmSync(tmp, { recursive: true, force: true }));

const done = async (slug, ms = 15000) => {
  const t0 = Date.now();
  for (;;) {
    const j = getJob(slug, { uri: tmp });
    if (j.state !== "running") return j;
    if (Date.now() - t0 > ms) throw new Error("timeout");
    await new Promise((r) => setTimeout(r, 20));
  }
};
const mkEncode = (inputsLog, failOnCall) => {
  let calls = 0;
  return async (bodies, o) => {
    calls += 1;
    if (failOnCall && calls === failOnCall) {
      const { SparseError } = require("../../../utils/sparse/errors");
      throw new SparseError("SPARSE_E_UNAVAILABLE", { port: 8004 });
    }
    inputsLog.push(...bodies);
    if (o?.onProgress) o.onProgress(bodies.length, bodies.length);
    return bodies.map((b, i) => ({ indices: [i + 1], values: [1] }));
  };
};
const mk = async (slug, n, mapper = legacyRow) =>
  db.createTable(
    slug,
    Array.from({ length: n }, (_, i) => mapper(i))
  );

test("300 legacy rows: completes, no dups, dense+text unchanged, inputs stripped", async () => {
  const t = await mk("ws", 300);
  const before = (await t.query().limit(300).toArray())
    .map((r) => [r.id, Array.from(r.vector).join(), r.text])
    .sort();
  const log = [];
  const job = startRebuild("ws", { uri: tmp, encode: mkEncode(log), cfg });
  expect(job.state).toBe("running");
  const j = await done("ws");
  expect(j.state).toBe("completed");
  expect(j.current).toBe(300);
  const t2 = await (await lancedb.connect(tmp)).openTable("ws");
  expect(await t2.countRows()).toBe(300);
  expect(await t2.countRows("sparse_idx IS NULL")).toBe(0);
  const after = (await t2.query().limit(300).toArray())
    .map((r) => [r.id, Array.from(r.vector).join(), r.text])
    .sort();
  expect(after).toEqual(before);
  expect(log.length).toBe(300);
  expect(log.every((b) => b.startsWith("body-"))).toBe(true);
  expect(locks.state("ws")).toBeNull();
  expect(getJob("ws", { uri: tmp }).state).toBe("completed");
  expect(fs.existsSync(path.join(tmp, "ws__sparse_rebuild.json"))).toBe(false);
});

test("interrupt after page 1 then rerun encodes only remainder", async () => {
  await mk("ws", 300);
  const log = [];
  startRebuild("ws", { uri: tmp, encode: mkEncode(log, 2), cfg });
  const j1 = await done("ws");
  expect(j1.state).toBe("failed");
  expect(j1.errorCode).toBe("SPARSE_E_UNAVAILABLE");
  expect(log.length).toBe(100);
  startRebuild("ws", { uri: tmp, encode: mkEncode(log), cfg });
  const j2 = await done("ws");
  expect(j2.state).toBe("completed");
  expect(log.length).toBe(300);
  const t = await (await lancedb.connect(tmp)).openTable("ws");
  expect(await t.countRows()).toBe(300);
});

test("second start while running returns same job", async () => {
  await mk("ws", 50);
  let release;
  const gate = new Promise((r) => (release = r));
  const enc = async (b) => {
    await gate;
    return b.map(() => ({ indices: [1], values: [1] }));
  };
  const a = startRebuild("ws", { uri: tmp, encode: enc, cfg });
  const b = startRebuild("ws", { uri: tmp, encode: enc, cfg });
  expect(b.id).toBe(a.id);
  release();
  expect((await done("ws")).state).toBe("completed");
});

test("oversized body fails preflight with TOO_LARGE, nothing written", async () => {
  const t = await mk("ws", 10, (i) =>
    legacyRow(i, i === 3 ? HDR + "x".repeat(1025) : HDR + body(i))
  );
  expect((await countOversized(t, cfg)).count).toBe(1);
  const log = [];
  startRebuild("ws", { uri: tmp, encode: mkEncode(log), cfg });
  const j = await done("ws");
  expect(j.state).toBe("failed");
  expect(j.errorCode).toBe("SPARSE_E_TOO_LARGE");
  expect(j.oversized).toBe(1);
  expect(j.detail.locations).toEqual(["f0.pdf#3"]);
  expect(JSON.stringify(j)).not.toContain("xxxx");
  expect(log.length).toBe(0);
  expect(fs.existsSync(path.join(tmp, "ws__sparse_rebuild.json"))).toBe(false);
});

test("real client path: POSTs of at most 4 inputs", async () => {
  await mk("ws", 40);
  const srv = await fake.start({ maxInputs: 16 });
  const OLD = process.env.SPARSE_BASE_PATH;
  process.env.SPARSE_BASE_PATH = `${srv.url}/v1`;
  try {
    startRebuild("ws", { uri: tmp, cfg });
    const j = await done("ws");
    expect(j.state).toBe("completed");
    const posts = srv.calls.filter((c) => c.method === "POST");
    expect(posts.length).toBe(10);
    expect(Math.max(...posts.map((c) => c.inputs))).toBeLessThanOrEqual(4);
  } finally {
    await srv.close();
    client._resetWarmState();
    if (OLD === undefined) delete process.env.SPARSE_BASE_PATH;
    else process.env.SPARSE_BASE_PATH = OLD;
  }
});

test("job.current advances inside a page via onProgress", async () => {
  await mk("ws", 8);
  const seen = [];
  let job;
  const enc = async (b, o) => {
    o.onProgress(3, b.length);
    seen.push(job.current);
    return b.map(() => ({ indices: [1], values: [1] }));
  };
  job = startRebuild("ws", { uri: tmp, encode: enc, cfg });
  await done("ws");
  expect(seen[0]).toBe(3);
});

test("import lock held -> synchronous KS_E_BUSY, no job", async () => {
  await mk("ws", 3);
  locks.acquire("ws", "import");
  let err;
  try {
    startRebuild("ws", { uri: tmp, encode: mkEncode([]), cfg });
  } catch (e) {
    err = e;
  }
  expect(err && err.code).toBe("KS_E_BUSY");
  expect(getJob("ws", { uri: tmp }).state).toBe("idle");
});

test("embed lock semantics during run", async () => {
  await mk("ws", 5);
  let release;
  const gate = new Promise((r) => (release = r));
  const enc = async (b) => {
    await gate;
    return b.map(() => ({ indices: [1], values: [1] }));
  };
  startRebuild("ws", { uri: tmp, encode: enc, cfg });
  expect(() => locks.acquire("ws", "embed")).not.toThrow();
  locks.release("ws", "embed");
  expect(() => locks.acquire("ws", "import")).toThrow();
  release();
  await done("ws");
  expect(locks.state("ws")).toBeNull();
});

test("table missing -> NAMESPACE_GONE", async () => {
  startRebuild("nope", { uri: tmp, encode: mkEncode([]), cfg });
  const j = await done("nope");
  expect(j.errorCode).toBe("REBUILD_E_NAMESPACE_GONE");
  expect(locks.state("nope")).toBeNull();
});

test("NULL count not decreasing -> NO_PROGRESS", async () => {
  await mk("ws", 5);
  // sabotage: write NULL sparse back by returning nulls
  const bad = async (b) => b.map(() => ({ indices: null, values: null }));
  startRebuild("ws", { uri: tmp, encode: bad, cfg });
  const j = await done("ws");
  expect(j.errorCode).toBe("REBUILD_E_NO_PROGRESS");
});

test("concurrent add() of sparse-bearing rows is not lost", async () => {
  const t = await mk("ws", 200);
  let added = false;
  const enc = async (b) => {
    if (!added) {
      added = true;
      const t2 = await (await lancedb.connect(tmp)).openTable("ws");
      await t2.add(
        buildTypedTable([
          { ...legacyRow(9001), sparse_idx: [1], sparse_val: [1] },
        ])
      );
    }
    return b.map(() => ({ indices: [1], values: [1] }));
  };
  startRebuild("ws", { uri: tmp, encode: enc, cfg });
  const j = await done("ws");
  expect(j.state).toBe("completed");
  const fresh = await (await lancedb.connect(tmp)).openTable("ws");
  expect(await fresh.countRows()).toBe(201);
  expect(await fresh.countRows("id = 'id9001'")).toBe(1);
  expect(await fresh.countRows("sparse_idx IS NULL")).toBe(0);
  expect(t).toBeDefined();
});

test("leftover marker -> interrupted; stripHeader exported", () => {
  fs.writeFileSync(path.join(tmp, "ws__sparse_rebuild.json"), "{}");
  expect(getJob("ws", { uri: tmp }).state).toBe("interrupted");
  expect(getJob("other", { uri: tmp }).state).toBe("idle");
  expect(stripHeader(HDR + "a")).toBe("a");
});

const mkMixed = async (slug) => {
  await db.createTable(
    slug,
    buildTypedTable([
      { ...legacyRow(10), id: "n1", sparse_idx: null, sparse_val: null },
      { ...legacyRow(11), id: "n2", sparse_idx: null, sparse_val: null },
      { ...legacyRow(1), id: "s1", sparse_idx: [1], sparse_val: [1] },
      { ...legacyRow(2), id: "s2", sparse_idx: [1], sparse_val: [1] },
    ])
  );
};
const META = { modelId: "m1", revision: "r1", vocabSize: 100 };
const metaEncode = (meta = META) => async (bodies, o) => {
  if (o?.onMeta) o.onMeta(meta);
  return bodies.map((b, i) => ({ indices: [i + 1], values: [1] }));
};

test("build record: completed rebuild of sparse-less table -> ready with encode meta", async () => {
  await mk("ws", 5);
  startRebuild("ws", { uri: tmp, encode: metaEncode(), cfg });
  const j = await done("ws");
  expect(j.state).toBe("completed");
  expect(sparseBuild.writeBuild).toHaveBeenCalledTimes(1);
  const [, slug, rec] = sparseBuild.writeBuild.mock.calls[0];
  expect(slug).toBe("ws");
  expect(rec).toMatchObject({ ...META, state: "ready" });
});

test("build record: existing sparse rows from a different build -> mixed", async () => {
  await mkMixed("ws");
  global.__priorBuild = {
    modelId: "old",
    revision: "r0",
    vocabSize: 100,
    state: "ready",
  };
  startRebuild("ws", { uri: tmp, encode: metaEncode(), cfg });
  const j = await done("ws");
  expect(j.state).toBe("completed");
  expect(sparseBuild.writeBuild.mock.calls[0][2].state).toBe("mixed");
});

test("build record: existing sparse rows with no record -> full rebuild -> ready (14-09)", async () => {
  await mkMixed("ws");
  startRebuild("ws", { uri: tmp, encode: metaEncode(), cfg });
  const j = await done("ws");
  expect(j.state).toBe("completed");
  expect(sparseBuild.writeBuild.mock.calls[0][2].state).toBe("ready");
});

test("build record: failed rebuilds never write", async () => {
  await mk("ws", 3, (i) =>
    legacyRow(i, i === 1 ? HDR + "x".repeat(1025) : HDR + body(i))
  );
  startRebuild("ws", { uri: tmp, encode: metaEncode(), cfg });
  expect((await done("ws")).errorCode).toBe("SPARSE_E_TOO_LARGE");
  expect(sparseBuild.writeBuild).toHaveBeenCalledTimes(0);

  _resetForTests();
  locks._resetForTests();
  await mk("ws2", 5);
  const bad = async (b) => b.map(() => ({ indices: null, values: null }));
  startRebuild("ws2", { uri: tmp, encode: bad, cfg });
  expect((await done("ws2")).errorCode).toBe("REBUILD_E_NO_PROGRESS");
  expect(sparseBuild.writeBuild).toHaveBeenCalledTimes(0);
});
