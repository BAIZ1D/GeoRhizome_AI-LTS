/* eslint-env jest */
const fs = require("fs");
const os = require("os");
const path = require("path");
const lancedb = require("@lancedb/lancedb");

// In-memory build record (mocked sparseBuild).
const mockRec = { v: null };
jest.mock("../../../utils/knowledgeSync/sparseBuild", () => ({
  ...jest.requireActual("../../../utils/knowledgeSync/sparseBuild"),
  readBuild: jest.fn(async () => mockRec.v),
  writeBuild: jest.fn(async (_tx, _slug, rec) => {
    mockRec.v = { ...rec };
  }),
  deleteBuild: jest.fn(async () => {
    mockRec.v = null;
  }),
}));
const locks = require("../../../utils/knowledgeSync/locks");
const {
  startRebuild,
  getJob,
  _resetForTests,
} = require("../../../utils/sparse/rebuild");
const {
  buildTypedTable,
  hasSparseColumns,
} = require("../../../utils/sparse/schema");
const { SparseError } = require("../../../utils/sparse/errors");

const cfg = {
  enabled: true,
  port: 8004,
  max_input_chars: 1024,
  max_inputs_per_request: 16,
  timeout_ms: 5000,
  cold_timeout_ms: 233000,
  rebuild_page_size: 10,
  rebuild_max_inputs_per_request: 4,
  rebuild_timeout_ms: 30000,
};
const N = 25;
const META_A = { modelId: "A", revision: "r", vocabSize: 100 };
const META_B = { modelId: "B", revision: "r", vocabSize: 100 };
const row = (i, extra = {}) => ({
  id: `id${i}`,
  vector: [0.1 * i, 0.2, 0.3, 0.4],
  text: `body-${i}`,
  content_hash: `h${i}`,
  source_filename: `f${i % 3}.pdf`,
  page_reference: i,
  ...extra,
});

let tmp, db;
beforeEach(async () => {
  tmp = fs.mkdtempSync(path.join(os.tmpdir(), "sparse-full-"));
  db = await lancedb.connect(tmp);
  _resetForTests();
  locks._resetForTests();
  mockRec.v = null;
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
const mkEncode = (meta, { failOnCall, tag = 9 } = {}) => {
  const st = { calls: 0, inputs: 0 };
  const fn = async (bodies, o) => {
    st.calls += 1;
    if (failOnCall && st.calls === failOnCall) {
      throw new SparseError("SPARSE_E_UNAVAILABLE", { port: 8004 });
    }
    st.inputs += bodies.length;
    if (o?.onMeta) o.onMeta(meta);
    return bodies.map(() => ({ indices: [tag], values: [tag] }));
  };
  fn.st = st;
  return fn;
};
const populated = async (slug, n, tag = 1, nullFrom = n) =>
  db.createTable(
    slug,
    buildTypedTable(
      Array.from({ length: n }, (_, i) =>
        row(i, {
          sparse_idx: i < nullFrom ? [tag] : null,
          sparse_val: i < nullFrom ? [tag] : null,
        })
      )
    )
  );
const open = async (slug) => (await lancedb.connect(tmp)).openTable(slug);
const allTagged = async (slug, tag) => {
  const t = await open(slug);
  const rows = await t.query().limit(1000).toArray();
  return rows.every((r) => Array.from(r.sparse_idx)[0] === tag);
};
const markerFile = () => path.join(tmp, "ws__sparse_rebuild.json");

test("1: mixed record on populated table -> all rows re-encoded, ready B", async () => {
  await populated("ws", N, 1);
  mockRec.v = { ...META_A, state: "mixed" };
  const enc = mkEncode(META_B);
  startRebuild("ws", { uri: tmp, encode: enc, cfg });
  const j = await done("ws");
  expect(j.state).toBe("completed");
  expect(j.mode).toBe("full");
  expect(enc.st.inputs).toBe(N);
  expect(await allTagged("ws", 9)).toBe(true);
  expect(mockRec.v).toMatchObject({ ...META_B, state: "ready" });
  expect(fs.existsSync(markerFile())).toBe(false);
});

test("2: legacy sparse rows and no record -> full -> ready", async () => {
  await populated("ws", N, 1);
  const enc = mkEncode(META_B);
  startRebuild("ws", { uri: tmp, encode: enc, cfg });
  const j = await done("ws");
  expect(j.mode).toBe("full");
  expect(enc.st.inputs).toBe(N);
  expect(mockRec.v).toMatchObject({ ...META_B, state: "ready" });
});

test("3: unknown record -> full -> ready", async () => {
  await populated("ws", N, 1);
  mockRec.v = {
    modelId: null,
    revision: null,
    vocabSize: null,
    state: "unknown",
  };
  const enc = mkEncode(META_B);
  startRebuild("ws", { uri: tmp, encode: enc, cfg });
  const j = await done("ws");
  expect(j.mode).toBe("full");
  expect(mockRec.v).toMatchObject({ ...META_B, state: "ready" });
});

test("4: ready record + complete table -> fill mode, no encode", async () => {
  await populated("ws", N, 1);
  mockRec.v = { ...META_A, state: "ready" };
  const enc = mkEncode(META_B);
  startRebuild("ws", { uri: tmp, encode: enc, cfg });
  const j = await done("ws");
  expect(j.state).toBe("completed");
  expect(j.mode).toBe("fill");
  expect(enc.st.calls).toBe(0);
  expect(mockRec.v).toMatchObject({ ...META_A, state: "ready" });
});

test("5: resume with stripped:true encodes only NULL rows; stripped:false strips again", async () => {
  await populated("ws", N, 1, 12); // rows 0..11 filled, 12..24 NULL
  fs.writeFileSync(
    markerFile(),
    JSON.stringify({ slug: "ws", full: true, stripped: true })
  );
  expect(getJob("ws", { uri: tmp }).state).toBe("interrupted");
  const enc = mkEncode(META_B);
  startRebuild("ws", { uri: tmp, encode: enc, cfg });
  const j = await done("ws");
  expect(j.mode).toBe("full");
  expect(enc.st.inputs).toBe(N - 12);
  const t = await open("ws");
  const rows = await t.query().limit(100).toArray();
  expect(rows.filter((r) => Array.from(r.sparse_idx)[0] === 1)).toHaveLength(
    12
  );
  expect(mockRec.v).toMatchObject({ ...META_B, state: "ready" });

  // stripped:false -> re-strip, everything re-encoded
  mockRec.v = null;
  fs.writeFileSync(
    markerFile(),
    JSON.stringify({ slug: "ws", full: true, stripped: false })
  );
  const enc2 = mkEncode(META_B, { tag: 7 });
  startRebuild("ws", { uri: tmp, encode: enc2, cfg });
  await done("ws");
  expect(enc2.st.inputs).toBe(N);
  expect(await allTagged("ws", 7)).toBe(true);
});

test("5b: corrupt marker is treated as non-full (T-14-36)", async () => {
  await populated("ws", 5, 1);
  mockRec.v = { ...META_A, state: "ready" };
  fs.writeFileSync(markerFile(), "{not json");
  const enc = mkEncode(META_B);
  startRebuild("ws", { uri: tmp, encode: enc, cfg });
  const j = await done("ws");
  expect(j.state).toBe("completed");
  expect(j.mode).toBe("fill");
});

test("6: oversized row -> fails before strip, sparse data intact", async () => {
  await db.createTable(
    "ws",
    buildTypedTable(
      Array.from({ length: 5 }, (_, i) =>
        row(i, {
          text: i === 3 ? "x".repeat(2000) : `body-${i}`,
          sparse_idx: [1],
          sparse_val: [1],
        })
      )
    )
  );
  mockRec.v = { ...META_A, state: "mixed" };
  const enc = mkEncode(META_B);
  startRebuild("ws", { uri: tmp, encode: enc, cfg });
  const j = await done("ws");
  expect(j.state).toBe("failed");
  expect(j.errorCode).toBe("SPARSE_E_TOO_LARGE");
  expect(enc.st.calls).toBe(0);
  const t = await open("ws");
  expect(await hasSparseColumns(t)).toBe(true);
  expect(await allTagged("ws", 1)).toBe(true);
  expect(mockRec.v).toMatchObject({ ...META_A, state: "mixed" });
  expect(fs.existsSync(markerFile())).toBe(false);
});

test("7: dense-only table -> columns re-added, ready record", async () => {
  await db.createTable(
    "ws",
    Array.from({ length: 12 }, (_, i) => row(i))
  );
  expect(await hasSparseColumns(await open("ws"))).toBe(false);
  const enc = mkEncode(META_B);
  startRebuild("ws", { uri: tmp, encode: enc, cfg });
  const j = await done("ws");
  expect(j.state).toBe("completed");
  expect(j.mode).toBe("fill");
  expect(await hasSparseColumns(await open("ws"))).toBe(true);
  expect(mockRec.v).toMatchObject({ ...META_B, state: "ready" });
});

test("8: encode failure mid-full-run -> failed, no record, resumable", async () => {
  await populated("ws", N, 1);
  mockRec.v = { ...META_A, state: "mixed" };
  const enc = mkEncode(META_B, { failOnCall: 2 });
  startRebuild("ws", { uri: tmp, encode: enc, cfg });
  const j = await done("ws");
  expect(j.state).toBe("failed");
  expect(mockRec.v).toBeNull(); // deleted at strip, never rewritten
  expect(locks.state("ws")).toBeNull();
  const t = await open("ws");
  expect(await t.countRows("sparse_idx IS NOT NULL")).toBeGreaterThan(0);
  expect(await t.countRows("sparse_idx IS NULL")).toBeGreaterThan(0);

  // rerun resumes without re-strip: only remaining NULL rows are encoded
  const remaining = await t.countRows("sparse_idx IS NULL");
  const enc2 = mkEncode(META_B);
  startRebuild("ws", { uri: tmp, encode: enc2, cfg });
  const j2 = await done("ws");
  expect(j2.state).toBe("completed");
  expect(enc2.st.inputs).toBe(remaining);
  expect(mockRec.v).toMatchObject({ ...META_B, state: "ready" });
});
