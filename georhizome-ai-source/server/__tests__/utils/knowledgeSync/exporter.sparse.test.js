const fs = require("fs");
const os = require("os");
const path = require("path");
const crypto = require("crypto");

process.env.STORAGE_DIR =
  process.env.STORAGE_DIR || path.join(os.tmpdir(), "ks-exps-init");

const mockStore = new Map();
const mockPrisma = {
  workspace_documents: { findMany: jest.fn() },
  document_vectors: { findMany: jest.fn() },
  system_settings: {
    findFirst: jest.fn(async ({ where }) =>
      mockStore.has(where.label) ? { value: mockStore.get(where.label) } : null
    ),
    upsert: jest.fn(async ({ where, create }) => {
      mockStore.set(where.label, create.value);
    }),
  },
};
jest.mock("../../../utils/prisma", () => mockPrisma);
jest.mock("../../../models/workspace", () => ({
  Workspace: {
    get: jest.fn(async ({ slug }) =>
      slug === "ws1" ? { id: 1, name: "WS One", slug: "ws1" } : null
    ),
  },
}));
jest.mock("../../../models/systemSettings", () => ({
  SystemSettings: {
    get: jest.fn(async ({ label }) =>
      mockStore.has(label) ? { value: mockStore.get(label) } : null
    ),
    _updateSettings: jest.fn(async (o) => {
      for (const [k, v] of Object.entries(o)) mockStore.set(k, v);
    }),
  },
}));
const mockSparseCfg = { modelName: "model-A", revision: "rev-A" };
jest.mock("../../../utils/sparse/config", () => ({
  loadSparseConfig: () => mockSparseCfg,
}));

const lancedb = require("@lancedb/lancedb");
const {
  exportWorkspace,
  exportSparseResponse,
} = require("../../../utils/knowledgeSync/exporter");
const locks = require("../../../utils/knowledgeSync/locks");
const {
  getKnowledgeSyncConfig,
} = require("../../../utils/knowledgeSync/config");
const { decryptFile } = require("../../../utils/knowledgeSync/crypto");
const { extractArchive } = require("../../../utils/knowledgeSync/archive");
const { validateManifest } = require("../../../utils/knowledgeSync/manifest");
const {
  computeSparseDigest,
} = require("../../../utils/knowledgeSync/sparseIntegrity");
const {
  computeVectorIdHash,
} = require("../../../utils/knowledgeSync/vectorIdHash");
const {
  buildTypedTable,
  hasSparseColumns,
} = require("../../../utils/sparse/schema");
const paths = require("../../../utils/knowledgeSync/paths");

const PW = "correct horse battery";
const N = 25;
const base = getKnowledgeSyncConfig();
const config = {
  ...base,
  chunk_size_bytes: 1024,
  scrypt: { ...base.scrypt, N: 1024 },
  allowedScryptParams: [{ N: 1024, r: base.scrypt.r, p: base.scrypt.p }],
  allowedChunkSizes: [1024],
};

let root;
let conn;
const OLD_ENV = { ...process.env };

const mkRows = (n, sparseUpTo) =>
  Array.from({ length: n }, (_, i) => ({
    id: `id${i}`,
    vector: [0.1 * i, 0.2],
    text: `t${i}`,
    sparse_idx: i < sparseUpTo ? [1, 2, 3 + i] : null,
    sparse_val: i < sparseUpTo ? [0.5, 0.25, 0.125] : null,
  }));
const setVectors = (ids) =>
  mockPrisma.document_vectors.findMany.mockResolvedValue(
    ids.map((vectorId) => ({ docId: "d1", vectorId }))
  );
const sparseTable = async (sparseUpTo, n = N) => {
  await conn.createTable("ws1", buildTypedTable(mkRows(n, sparseUpTo)), {
    mode: "overwrite",
  });
  setVectors(mkRows(n, 0).map((r) => r.id));
};
const denseTable = async (n = N) => {
  await conn.createTable(
    "ws1",
    mkRows(n, 0).map(({ id, vector, text }) => ({ id, vector, text })),
    { mode: "overwrite" }
  );
  setVectors(mkRows(n, 0).map((r) => r.id));
};
const putRecord = (rec) =>
  mockStore.set(
    "ks_sparse_build_ws1",
    JSON.stringify({ ...rec, updatedAt: "2026-01-01T00:00:00.000Z" })
  );
const READY_A = {
  modelId: "model-A",
  revision: "rev-A",
  vocabSize: 1000,
  state: "ready",
};

beforeEach(async () => {
  mockStore.clear();
  mockSparseCfg.modelName = "model-A";
  mockSparseCfg.revision = "rev-A";
  root = fs.mkdtempSync(path.join(os.tmpdir(), "ks-exps-"));
  process.env.STORAGE_DIR = root;
  process.env.NODE_ENV = "test";
  locks._resetForTests();
  conn = await lancedb.connect(path.join(root, "lancedb"));
  fs.mkdirSync(path.join(root, "documents", "custom-documents"), {
    recursive: true,
  });
  fs.writeFileSync(
    path.join(root, "documents", "custom-documents", "doc1.json"),
    JSON.stringify({ title: "t" })
  );
  mockPrisma.workspace_documents.findMany.mockResolvedValue([
    {
      docId: "d1",
      filename: "doc1.json",
      docpath: "custom-documents/doc1.json",
      metadata: null,
      pinned: false,
      watched: false,
      createdAt: new Date(),
    },
  ]);
});
afterEach(() => {
  process.env = { ...OLD_ENV };
  fs.rmSync(root, { recursive: true, force: true });
});

// Decrypt + extract + validate; returns {manifest, dest}.
async function open(res, tag) {
  const staging = paths.stagingRoot({ config });
  const tarPath = path.join(staging, `${tag}.tar`);
  await decryptFile(res.archivePath, tarPath, PW, {
    config,
    stagingDir: staging,
  });
  const dest = path.join(staging, `${tag}-x`);
  await extractArchive(tarPath, dest, { config });
  const plain = path.join(staging, `${tag}-m.json`);
  await decryptFile(path.join(dest, "manifest.enc"), plain, PW, {
    config,
    stagingDir: staging,
  });
  const manifest = validateManifest(
    JSON.parse(fs.readFileSync(plain, "utf-8"))
  );
  const c = await lancedb.connect(path.join(dest, "lancedb"));
  const table = await c.openTable("ws1");
  return { manifest, dest, table };
}
const run = () => exportWorkspace({ slug: "ws1", passphrase: PW, config });

test("sparse table + ready record -> v2 with sparse block and columns", async () => {
  await sparseTable(N);
  putRecord(READY_A);
  const res = await run();
  const { manifest, table } = await open(res, "c1");
  expect(manifest.formatVersion).toBe(2);
  expect(manifest.sparse).toMatchObject({
    modelId: "model-A",
    revision: "rev-A",
    vocabSize: 1000,
    buildState: "ready",
    rowsWithSparse: N,
  });
  expect(manifest.sparse.digest).toBe(await computeSparseDigest(table, N));
  expect(await hasSparseColumns(table)).toBe(true);
  expect(res.sparseSummary).toEqual({
    state: "ready",
    rowCount: N,
    rowsWithSparse: N,
  });
});

test("dense-only -> v1, no sparse key, legacy hash", async () => {
  await denseTable();
  const res = await run();
  const { manifest, table } = await open(res, "c2");
  expect(manifest.formatVersion).toBe(1);
  expect("sparse" in manifest).toBe(false);
  expect(manifest.vectorIdHash).toBe(await computeVectorIdHash(table));
  expect(res.sparseSummary).toBeNull();
});

test("sparse columns with zero sparse rows -> v1, columns stripped", async () => {
  await sparseTable(0);
  const res = await run();
  const { manifest, table } = await open(res, "c3");
  expect(manifest.formatVersion).toBe(1);
  expect("sparse" in manifest).toBe(false);
  expect(await hasSparseColumns(table)).toBe(false);
  // live table untouched
  const live = await conn.openTable("ws1");
  expect(await hasSparseColumns(live)).toBe(true);
});

test("partial coverage -> v2 honest count, needs_rebuild", async () => {
  await sparseTable(20);
  putRecord(READY_A);
  const res = await run();
  const { manifest } = await open(res, "c4");
  expect(manifest.formatVersion).toBe(2);
  expect(manifest.sparse.rowsWithSparse).toBe(20);
  expect(res.sparseSummary.state).toBe("needs_rebuild");
});

test("no record + sparse rows -> unknown with null identity", async () => {
  await sparseTable(N);
  const res = await run();
  const { manifest } = await open(res, "c5");
  expect(manifest.sparse).toMatchObject({
    buildState: "unknown",
    modelId: null,
    revision: null,
    vocabSize: null,
  });
  expect(res.sparseSummary.state).toBe("needs_rebuild");
});

test("mixed record -> buildState mixed", async () => {
  await sparseTable(N);
  putRecord({ ...READY_A, state: "mixed" });
  const res = await run();
  const { manifest } = await open(res, "c6");
  expect(manifest.sparse.buildState).toBe("mixed");
  expect(manifest.sparse.modelId).toBeNull();
});

test("config change after encode still reports recorded build A", async () => {
  await sparseTable(N);
  putRecord(READY_A);
  mockSparseCfg.modelName = "model-B";
  mockSparseCfg.revision = "rev-B";
  const res = await run();
  const { manifest } = await open(res, "c7");
  expect(manifest.sparse.modelId).toBe("model-A");
  expect(manifest.sparse.revision).toBe("rev-A");
});

test("v2 hash covers rows beyond the first 10", async () => {
  await sparseTable(N);
  putRecord(READY_A);
  const a = await run();
  const t = await conn.openTable("ws1");
  await t.update({ where: "id = 'id20'", values: { id: "idX" } });
  setVectors(mkRows(N, 0).map((r) => (r.id === "id20" ? "idX" : r.id)));
  const b = await run();
  expect(b.manifest.vectorIdHash).not.toBe(a.manifest.vectorIdHash);
});

describe("exportSparseResponse", () => {
  test("null for v1", () => {
    expect(exportSparseResponse(null)).toBeNull();
  });
  test("exposes only state + counts", () => {
    const out = exportSparseResponse({
      state: "ready",
      rowCount: 5,
      rowsWithSparse: 5,
      digest: "x",
      modelId: "m",
    });
    expect(out).toEqual({ state: "ready", rowCount: 5, rowsWithSparse: 5 });
    expect(Object.keys(out).sort()).toEqual([
      "rowCount",
      "rowsWithSparse",
      "state",
    ]);
  });
  test("needs_rebuild passes through", () => {
    expect(
      exportSparseResponse({
        state: "needs_rebuild",
        rowCount: 5,
        rowsWithSparse: 2,
      }).state
    ).toBe("needs_rebuild");
  });
});

test("W19 archive size overhead per row (small-fixture extrapolation)", async () => {
  await denseTable();
  const dense = await run();
  await sparseTable(N);
  putRecord(READY_A);
  const sp = await run();
  const dPerRow = dense.bytes / N;
  const sPerRow = sp.bytes / N;
  const overhead = sPerRow - dPerRow;
  const projected = config.max_extract_bytes / sPerRow;
  // eslint-disable-next-line no-console
  console.log(
    `W19 dense=${dPerRow.toFixed(1)}B/row sparse=${sPerRow.toFixed(
      1
    )}B/row overhead=${overhead.toFixed(1)}B/row projectedRowsAtMax=${Math.floor(
      projected
    )}`
  );
  expect(overhead).toBeGreaterThan(0);
  expect(Number.isFinite(projected)).toBe(true);
  expect(crypto).toBeDefined();
});
