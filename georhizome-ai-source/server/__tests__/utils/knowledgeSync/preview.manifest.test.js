const fs = require("fs");
const os = require("os");
const path = require("path");
const tar = require("tar");

process.env.STORAGE_DIR =
  process.env.STORAGE_DIR || path.join(os.tmpdir(), "ks-stg-init");

const mockStore = new Map();
let mockWs = async ({ slug }) =>
  slug === "ws1" ? { id: 1, name: "WS One", slug: "ws1" } : null;
const mockPrisma = {
  workspace_documents: {
    findMany: jest.fn(),
    create: jest.fn(),
    update: jest.fn(),
    delete: jest.fn(),
    deleteMany: jest.fn(),
  },
  document_vectors: { findMany: jest.fn() },
  workspaces: { create: jest.fn(), update: jest.fn() },
  $transaction: jest.fn(),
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
    get: jest.fn(async (c) => mockWs(c)),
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

let mockLocal = { modelId: "m", revision: "r1" };
jest.mock("../../../utils/knowledgeSync/sparseBuild", () => ({
  effectiveSparseBuild: () => mockLocal,
}));

const lancedb = require("@lancedb/lancedb");
const { exportWorkspace } = require("../../../utils/knowledgeSync/exporter");
const preview = require("../../../utils/knowledgeSync/preview");
const locks = require("../../../utils/knowledgeSync/locks");
const {
  getKnowledgeSyncConfig,
} = require("../../../utils/knowledgeSync/config");
const {
  decryptFile,
  encryptFile,
} = require("../../../utils/knowledgeSync/crypto");
const {
  extractArchive,
  packDirectory,
} = require("../../../utils/knowledgeSync/archive");
const paths = require("../../../utils/knowledgeSync/paths");
const { makeArchiveKit } = require("../../__testhelpers__/sparseArchive");

const PW = "correct horse battery";
const base = getKnowledgeSyncConfig();
const config = {
  ...base,
  chunk_size_bytes: 1024,
  scrypt: { ...base.scrypt, N: 1024 },
  allowedScryptParams: [{ N: 1024, r: base.scrypt.r, p: base.scrypt.p }],
  allowedChunkSizes: [1024],
};
let root;
let archivePath;
let exported;
const OLD_ENV = { ...process.env };

beforeEach(async () => {
  mockLocal = { modelId: "m", revision: "r1" };
  mockWs = async ({ slug }) =>
    slug === "ws1" ? { id: 1, name: "WS One", slug: "ws1" } : null;
  mockStore.clear();
  root = fs.mkdtempSync(path.join(os.tmpdir(), "ks-stg-"));
  process.env.STORAGE_DIR = root;
  process.env.NODE_ENV = "test";
  process.env.EMBEDDING_DIMENSION = "2";
  locks._resetForTests();
  const conn = await lancedb.connect(path.join(root, "lancedb"));
  await conn.createTable("ws1", [
    { id: "v1", vector: [0.1, 0.2], text: "a" },
    { id: "v2", vector: [0.3, 0.4], text: "b" },
  ]);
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
  mockPrisma.document_vectors.findMany.mockResolvedValue([
    { docId: "d1", vectorId: "v1" },
    { docId: "d1", vectorId: "v2" },
  ]);
  const res = await exportWorkspace({ slug: "ws1", passphrase: PW, config });
  archivePath = res.archivePath;
  exported = res;
});
afterEach(() => {
  process.env = { ...OLD_ENV };
  fs.rmSync(root, { recursive: true, force: true });
});

function setLocal(docs) {
  mockPrisma.workspace_documents.findMany.mockImplementation(
    async ({ where }) => {
      if (where.docId)
        return docs.filter((d) => where.docId.in.includes(d.docId));
      return docs.filter((d) => d.workspaceId === where.workspaceId);
    }
  );
}
const D = (docId, docpath, workspaceId = 1) => ({
  docId,
  filename: docpath,
  docpath,
  workspaceId,
});
const both = async () => {
  const full = await preview.previewImport({
    archiveName: path.basename(archivePath),
    passphrase: PW,
    userId: 7,
    config,
  });
  const fromManifest = await preview.previewFromManifest({
    manifest: exported.manifest,
    docs: exported.docs,
    indexTotalSize: 123,
  });
  return { full, fromManifest };
};
const strip = ({ previewId: _p, archiveBytes: _a, ...rest }) => rest;

test("previewFromManifest equals previewImport (matched, local-only docs)", async () => {
  setLocal([D("d1", "custom-documents/doc1.json"), D("m1", "a/y.json")]);
  const { full, fromManifest } = await both();
  expect(strip(fromManifest)).toEqual(strip(full));
  expect(fromManifest.previewId).toBeNull();
  expect(fromManifest.archiveBytes).toBe(123);
  expect(fromManifest.localOnlyDocs.map((d) => d.docId)).toEqual(["m1"]);
});

test("previewFromManifest equals previewImport (unmatched target)", async () => {
  mockWs = async () => null;
  setLocal([]);
  const { full, fromManifest } = await both();
  expect(strip(fromManifest)).toEqual(strip(full));
  expect(fromManifest.target.matched).toBe(false);
});

test("previewFromManifest reports incompatible embedder as blocking", async () => {
  setLocal([D("d1", "custom-documents/doc1.json")]);
  process.env.EMBEDDING_MODEL_PREF = "other/model";
  const { full, fromManifest } = await both();
  expect(fromManifest.compatibility.ok).toBe(false);
  expect(fromManifest.blocking).toContain("KS_E_EMBEDDER_MISMATCH");
  expect(strip(fromManifest)).toEqual(strip(full));
});

describe("sparse advisory (separate from blocking)", () => {
  const sp = (over = {}) => ({
    buildState: "ready",
    modelId: "m",
    revision: "r1",
    vocabSize: 1000,
    rowsWithSparse: 2,
    digest: "a".repeat(64),
    ...over,
  });
  const v2 = (over) => ({
    ...exported.manifest,
    formatVersion: 2,
    sparse: sp(over),
  });
  const remote = async (manifest) => {
    setLocal([D("d1", "custom-documents/doc1.json")]);
    return preview.previewFromManifest({
      manifest,
      docs: exported.docs,
      indexTotalSize: 1,
    });
  };
  const unknown = {
    buildState: "unknown",
    modelId: null,
    revision: null,
    vocabSize: null,
  };

  test.each([
    ["v1", () => ({ ...exported.manifest, formatVersion: 1 }), "v1_archive"],
    ["mixed", () => v2({ buildState: "mixed" }), "mixed"],
    ["unknown", () => v2(unknown), "unknown"],
    ["mismatch", () => v2({ modelId: "other" }), "build_mismatch"],
    ["partial", () => v2({ rowsWithSparse: 1 }), "partial"],
    ["ready", () => v2({}), null],
  ])("%s", async (_n, make, reason) => {
    const m = make();
    if (m.formatVersion === 1) delete m.sparse;
    const r = await remote(m);
    expect(r.sparse).toEqual({
      state: reason ? "needs_rebuild" : "ready",
      reason,
      rowCount: exported.manifest.rowCount,
      rowsWithSparse: m.formatVersion === 2 ? m.sparse.rowsWithSparse : 0,
    });
    expect(r.sparse).not.toHaveProperty("build");
    const baseline = await remote({ ...exported.manifest });
    expect(r.blocking).toEqual(baseline.blocking);
    expect(r.compatibility).toEqual(baseline.compatibility);
    expect(r.blocking.some((c) => /SPARSE/.test(c))).toBe(false);
  });
});

test("B2: re-sealed tampered sparse archive -> blocking preview, no throw", async () => {
  const kit = makeArchiveKit({ config, PW });
  const name = await kit.tamper(await kit.buildArchive("t.grks"));
  setLocal([]);
  const r = await preview.previewImport({
    archiveName: name,
    passphrase: PW,
    userId: 7,
    config,
  });
  expect(r.blocking).toEqual(["KS_E_SPARSE_INTEGRITY"]);
  expect(r.previewId).toBeNull();
  expect(r.sparse).toBeNull();
  expect(r.compatibility === null).toBe(true);
  const stg = paths.stagingRoot({ config });
  expect(
    fs.existsSync(stg) ? fs.readdirSync(stg).filter((n) => n !== "exports") : []
  ).toEqual([]);
});

test("local preview exposes public sparse; internal build persisted in preview.json", async () => {
  const kit = makeArchiveKit({ config, PW });
  const name = await kit.buildArchive("ok.grks");
  setLocal([]);
  const r = await preview.previewImport({
    archiveName: name,
    passphrase: PW,
    userId: 7,
    config,
  });
  expect(r.sparse).toEqual({
    state: "ready",
    reason: null,
    rowCount: 25,
    rowsWithSparse: 25,
  });
  expect(r.blocking.some((c) => /SPARSE/.test(c))).toBe(false);
  const meta = JSON.parse(
    fs.readFileSync(
      path.join(paths.stagingRoot({ config }), r.previewId, "preview.json"),
      "utf-8"
    )
  );
  expect(meta.sparse.build).toMatchObject({ modelId: "m", state: "ready" });
  await require("../../../utils/knowledgeSync/stage").discardStaged(
    r.previewId,
    { config }
  );
});
