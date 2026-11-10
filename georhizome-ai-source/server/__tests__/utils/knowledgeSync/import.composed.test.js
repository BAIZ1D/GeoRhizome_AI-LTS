const fs = require("fs");
const os = require("os");
const path = require("path");

process.env.STORAGE_DIR =
  process.env.STORAGE_DIR || path.join(os.tmpdir(), "ks-comp-init");

let mockWsList = [];
const mockW = {
  get: jest.fn(
    async (c) =>
      mockWsList.find((w) =>
        c.slug ? w.slug === c.slug : w.name === c.name
      ) || null
  ),
  new: jest.fn(async (name) => {
    const w = {
      id: 9,
      name,
      slug: name.toLowerCase().replace(/\s+/g, "-"),
      openAiTemp: null,
    };
    mockWsList.push(w);
    return { workspace: w, message: null };
  }),
  delete: jest.fn(async () => true),
  update: jest.fn(),
};
const mockSettings = new Map();
jest.mock(
  "../../../utils/prisma",
  () => require("../../../__testhelpers__/memdb").db
);
jest.mock("../../../models/workspace", () => ({ Workspace: mockW }));
jest.mock("../../../models/systemSettings", () => ({
  SystemSettings: {
    get: jest.fn(async ({ label }) =>
      mockSettings.has(label) ? { value: mockSettings.get(label) } : null
    ),
    _updateSettings: jest.fn(async (o) => {
      for (const [k, v] of Object.entries(o)) mockSettings.set(k, v);
    }),
  },
}));
const mockSparseCfg = { modelName: "model-A", revision: "rev-A" };
jest.mock("../../../utils/sparse/config", () => ({
  loadSparseConfig: () => mockSparseCfg,
}));

const lancedb = require("@lancedb/lancedb");
const memdb = require("../../../__testhelpers__/memdb");
const { PW, testConfig } = require("../../../__testhelpers__/ksfixture");
const {
  exportWorkspace,
} = require("../../../utils/knowledgeSync/exporter");
const preview = require("../../../utils/knowledgeSync/preview");
const { confirmImport } = require("../../../utils/knowledgeSync/importer");
const sparseBuild = require("../../../utils/knowledgeSync/sparseBuild");
const locks = require("../../../utils/knowledgeSync/locks");
const paths = require("../../../utils/knowledgeSync/paths");
const {
  buildTypedTable,
  hasSparseColumns,
} = require("../../../utils/sparse/schema");

const config = testConfig();
const OLD_ENV = { ...process.env };
const N = 12;
const READY_A = {
  modelId: "model-A",
  revision: "rev-A",
  vocabSize: 1000,
  state: "ready",
};
let root;

async function exportSparse() {
  process.env.STORAGE_DIR = root;
  process.env.NODE_ENV = "test";
  process.env.EMBEDDING_DIMENSION = "2";
  process.env.EMBEDDING_MODEL_PREF = "emb";
  memdb.reset();
  mockWsList = [{ id: 1, name: "WS One", slug: "ws1", openAiTemp: null }];
  const conn = await lancedb.connect(path.join(root, "lancedb"));
  const rows = Array.from({ length: N }, (_, i) => ({
    id: `id${i}`,
    vector: [0.1 * i, 0.2],
    text: `t${i}`,
    sparse_idx: [1, 2, 3 + i],
    sparse_val: [0.5, 0.25, 0.125],
  }));
  await conn.createTable("ws1", buildTypedTable(rows));
  const dir = path.join(root, "documents", "custom-documents");
  fs.mkdirSync(dir, { recursive: true });
  fs.writeFileSync(path.join(dir, "doc1.json"), JSON.stringify({ title: "t" }));
  memdb.state.docs.push({
    id: 1,
    docId: "d1",
    filename: "doc1.json",
    docpath: "custom-documents/doc1.json",
    workspaceId: 1,
    metadata: null,
    pinned: false,
    watched: false,
    createdAt: new Date(),
    lastUpdatedAt: new Date(),
  });
  memdb.state.nextId = 2;
  rows.forEach((r) => memdb.state.vecs.push({ docId: "d1", vectorId: r.id }));
  memdb.state.settings.set(
    sparseBuild.buildLabel("ws1"),
    JSON.stringify({ ...READY_A, updatedAt: "2026-01-01T00:00:00.000Z" })
  );
  const res = await exportWorkspace({ slug: "ws1", passphrase: PW, config });
  const name = path.basename(res.archivePath);
  // fresh machine: only the archive remains
  fs.rmSync(path.join(root, "lancedb"), { recursive: true, force: true });
  fs.rmSync(path.join(root, "documents"), { recursive: true, force: true });
  memdb.reset();
  mockWsList = [];
  return name;
}

beforeEach(() => {
  root = fs.mkdtempSync(path.join(os.tmpdir(), "ks-comp-"));
  locks._resetForTests();
  mockSettings.clear();
  mockSparseCfg.modelName = "model-A";
  mockSparseCfg.revision = "rev-A";
});
afterEach(() => {
  process.env = { ...OLD_ENV };
  fs.rmSync(root, { recursive: true, force: true });
});

async function importIt(name) {
  const p = await preview.previewImport({
    archiveName: name,
    passphrase: PW,
    userId: 7,
    config,
  });
  const r = await confirmImport({
    previewId: p.previewId,
    userId: 7,
    passphrase: PW,
    config,
  });
  return { p, r };
}
const liveTable = async (slug) =>
  (await lancedb.connect(paths.lancedbRoot())).openTable(slug);

test("export v2 -> stage -> confirm: workspace is ready, record equals archive build", async () => {
  const name = await exportSparse();
  const { p, r } = await importIt(name);
  expect(p.sparse).toMatchObject({ state: "ready", reason: null });
  expect(r.sparse).toMatchObject({
    state: "ready",
    rowCount: N,
    rowsWithSparse: N,
  });
  expect(r.sparse).not.toHaveProperty("build");
  expect(await hasSparseColumns(await liveTable(r.slug))).toBe(true);
  expect(await sparseBuild.readBuild(r.slug)).toMatchObject(READY_A);
});

test("different local revision -> needs_rebuild/build_mismatch, columns absent, no record", async () => {
  const name = await exportSparse();
  mockSparseCfg.revision = "rev-B";
  const { p, r } = await importIt(name);
  expect(p.sparse).toMatchObject({
    state: "needs_rebuild",
    reason: "build_mismatch",
  });
  expect(r.sparse).toMatchObject({
    state: "needs_rebuild",
    reason: "build_mismatch",
  });
  expect(await hasSparseColumns(await liveTable(r.slug))).toBe(false);
  expect(await sparseBuild.readBuild(r.slug)).toBeNull();
});
