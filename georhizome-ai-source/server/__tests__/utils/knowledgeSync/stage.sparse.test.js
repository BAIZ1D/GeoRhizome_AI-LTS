const fs = require("fs");
const os = require("os");
const path = require("path");

process.env.STORAGE_DIR =
  process.env.STORAGE_DIR || path.join(os.tmpdir(), "ks-sps-init");

let mockLocal = { modelId: "m", revision: "r1" };
jest.mock("../../../utils/knowledgeSync/sparseBuild", () => ({
  effectiveSparseBuild: () => mockLocal,
}));

const lancedb = require("@lancedb/lancedb");
const stage = require("../../../utils/knowledgeSync/stage");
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
const { buildManifest } = require("../../../utils/knowledgeSync/manifest");
const {
  computeVectorIdHashFull,
  computeVectorIdHash,
} = require("../../../utils/knowledgeSync/vectorIdHash");
const {
  computeSparseDigest,
} = require("../../../utils/knowledgeSync/sparseIntegrity");
const { buildTypedTable } = require("../../../utils/sparse/schema");
const { sha256File, listFiles } = require("../../../utils/knowledgeSync/util");
const paths = require("../../../utils/knowledgeSync/paths");

const PW = "correct horse battery";
const base = getKnowledgeSyncConfig();
const config = {
  ...base,
  chunk_size_bytes: 1024,
  scrypt: { ...base.scrypt, N: 1024 },
  allowedScryptParams: [{ N: 1024, r: base.scrypt.r, p: base.scrypt.p }],
  allowedChunkSizes: [1024],
};
const N = 25;
let root;
const OLD_ENV = { ...process.env };

beforeEach(() => {
  root = fs.mkdtempSync(path.join(os.tmpdir(), "ks-sps-"));
  process.env.STORAGE_DIR = root;
  process.env.NODE_ENV = "test";
  process.env.EMBEDDING_DIMENSION = "2";
  locks._resetForTests();
  mockLocal = { modelId: "m", revision: "r1" };
  fs.mkdirSync(paths.exportsDir({ config }), { recursive: true });
});
afterEach(() => {
  process.env = { ...OLD_ENV };
  fs.rmSync(root, { recursive: true, force: true });
});

const staging = () => paths.stagingRoot({ config });
const leftovers = () =>
  fs.existsSync(staging())
    ? fs.readdirSync(staging()).filter((n) => n !== "exports")
    : [];
const code = async (p) => {
  try {
    await p;
  } catch (e) {
    return e.code;
  }
  return null;
};

const mkRows = (n, nullFrom = Infinity, over = {}) =>
  Array.from({ length: n }, (_, i) => ({
    id: `v${i}`,
    vector: [0.1 * i, 0.2],
    text: `t${i}`,
    sparse_idx: i >= nullFrom ? null : [1, 2, 3 + i],
    sparse_val: i >= nullFrom ? null : [0.5, 0.25, 0.125],
    ...(over[i] || {}),
  }));

async function sealManifest(x, manifest) {
  const files = [];
  for (const rel of (await listFiles(x)).filter((r) => r !== "manifest.enc")) {
    const p = path.join(x, rel);
    files.push({
      path: rel,
      size: fs.statSync(p).size,
      sha256: await sha256File(p),
    });
  }
  const m = { ...manifest, files };
  const mj = path.join(x, "manifest.json");
  fs.writeFileSync(mj, JSON.stringify(m));
  await encryptFile(mj, path.join(x, "manifest.enc"), PW, { config });
  fs.rmSync(mj, { force: true });
  return m;
}

async function packEncrypt(x, name) {
  const w = fs.mkdtempSync(path.join(os.tmpdir(), "ks-sps-w-"));
  const t = path.join(w, "b.tar");
  await packDirectory(x, t, ["manifest.enc", "lancedb", "documents", "db"]);
  const out = path.join(paths.exportsDir({ config }), name);
  await encryptFile(t, out, PW, { config });
  fs.rmSync(w, { recursive: true, force: true });
  return name;
}

/**
 * Builds an archive from scratch (exporter wiring lives in another plan).
 * sparse: null -> v1 manifest; else v2 block overrides.
 */
async function buildArchive(
  name,
  { rows = mkRows(N), columns = true, sparse = {}, v1 = false } = {}
) {
  const x = fs.mkdtempSync(path.join(os.tmpdir(), "ks-sps-x-"));
  fs.mkdirSync(path.join(x, "lancedb"));
  fs.mkdirSync(path.join(x, "documents"));
  fs.mkdirSync(path.join(x, "db"));
  const conn = await lancedb.connect(path.join(x, "lancedb"));
  const table = await conn.createTable(
    "ws1",
    columns
      ? buildTypedTable(rows)
      : lancedb.makeArrowTable(
          rows.map(({ sparse_idx: _a, sparse_val: _b, ...r }) => r)
        )
  );
  fs.writeFileSync(path.join(x, "documents", "doc1.json"), "{}");
  fs.writeFileSync(
    path.join(x, "db", "rows.json"),
    JSON.stringify({
      workspace: { name: "WS One", slug: "ws1" },
      docs: [
        {
          docId: "d1",
          filename: "doc1.json",
          file: "doc1.json",
          metadata: null,
          pinned: false,
          watched: false,
          createdAt: new Date().toISOString(),
        },
      ],
      vectors: rows.map((r) => ({ docId: "d1", vectorId: r.id })),
    })
  );
  const fields = {
    workspace: { name: "WS One", slug: "ws1", randomId: "aaaaaaa1" },
    versionId: 1,
    embedder: {
      modelId: "e",
      dimension: 2,
      normalization: true,
      prefixes: { query: "", document: "" },
    },
    chunking: { chunkSize: 1000, overlap: 20 },
    rowCount: rows.length,
    vectorIdHash: v1
      ? await computeVectorIdHash(table)
      : await computeVectorIdHashFull(table, rows.length),
    files: [],
    versions: { lancedb: "0", app: "0" },
  };
  if (!v1)
    fields.sparse = {
      buildState: "ready",
      modelId: "m",
      revision: "r1",
      vocabSize: 1000,
      rowsWithSparse: rows.filter((r) => r.sparse_idx).length,
      digest: await computeSparseDigest(table, rows.length),
      ...sparse,
    };
  await sealManifest(x, buildManifest(fields));
  await packEncrypt(x, name);
  fs.rmSync(x, { recursive: true, force: true });
  return name;
}

// Re-seal: alter row 20's sparse values, valid file hashes, new manifest.enc.
async function tamper(name) {
  const w = path.join(staging(), "tamper-" + name);
  fs.mkdirSync(w, { recursive: true });
  const archive = path.join(paths.exportsDir({ config }), name);
  const t = path.join(w, "a.tar");
  await decryptFile(archive, t, PW, { config, stagingDir: staging() });
  const x = path.join(w, "x");
  await extractArchive(t, x, { config });
  const mj = path.join(w, "m.json");
  await decryptFile(path.join(x, "manifest.enc"), mj, PW, {
    config,
    stagingDir: staging(),
  });
  const manifest = JSON.parse(fs.readFileSync(mj, "utf-8"));
  fs.rmSync(path.join(x, "lancedb", "ws1.lance"), { recursive: true });
  const conn = await lancedb.connect(path.join(x, "lancedb"));
  await conn.createTable(
    "ws1",
    buildTypedTable(
      mkRows(N, Infinity, { 20: { sparse_val: [0.5, 0.25, 0.5] } })
    )
  );
  await sealManifest(x, manifest);
  const out = await packEncrypt(x, "tampered-" + name);
  fs.rmSync(w, { recursive: true, force: true });
  return out;
}

const stg = (archiveName) =>
  stage.stageArchive({ archiveName, passphrase: PW, config });
async function stagedColumns(s) {
  const conn = await lancedb.connect(path.dirname(s.stagedLance));
  const t = await conn.openTable("ws1");
  return (await t.schema()).fields.map((f) => f.name);
}
const sparseCols = (names) => names.filter((n) => n.startsWith("sparse_"));

test("(a) v2 matching build full coverage -> ready, columns kept", async () => {
  const s = await stg(await buildArchive("a.grks"));
  expect(s.sparse).toMatchObject({
    state: "ready",
    reason: null,
    rowCount: N,
    rowsWithSparse: N,
    build: { modelId: "m", revision: "r1", vocabSize: 1000, state: "ready" },
  });
  expect(sparseCols(await stagedColumns(s))).toHaveLength(2);
  await stage.discardStaged(s.jobId, { config });
});

test("(b) v1 archive -> v1_archive, columns absent", async () => {
  const s = await stg(
    await buildArchive("b.grks", { v1: true, columns: false })
  );
  expect(s.sparse).toMatchObject({
    state: "needs_rebuild",
    reason: "v1_archive",
    rowsWithSparse: 0,
    build: null,
  });
  expect(sparseCols(await stagedColumns(s))).toHaveLength(0);
  await stage.discardStaged(s.jobId, { config });
});

test("(c) build mismatch drops columns from the staged copy only", async () => {
  const name = await buildArchive("c.grks", { sparse: { modelId: "other" } });
  const file = path.join(paths.exportsDir({ config }), name);
  const before = await sha256File(file);
  const s = await stg(name);
  expect(s.sparse).toMatchObject({
    state: "needs_rebuild",
    reason: "build_mismatch",
  });
  expect(sparseCols(await stagedColumns(s))).toHaveLength(0);
  expect(await sha256File(file)).toBe(before);
  await stage.discardStaged(s.jobId, { config });
});

test.each([
  ["mixed", "(d)"],
  ["unknown", "(e)"],
])("%s buildState -> needs_rebuild, dropped", async (state) => {
  const s = await stg(
    await buildArchive(`${state}.grks`, {
      sparse:
        state === "mixed"
          ? { buildState: "mixed" }
          : {
              buildState: "unknown",
              modelId: null,
              revision: null,
              vocabSize: null,
            },
    })
  );
  expect(s.sparse).toMatchObject({ state: "needs_rebuild", reason: state });
  expect(sparseCols(await stagedColumns(s))).toHaveLength(0);
  await stage.discardStaged(s.jobId, { config });
});

test("(f) partial coverage -> partial, dropped", async () => {
  const s = await stg(await buildArchive("f.grks", { rows: mkRows(N, 20) }));
  expect(s.sparse).toMatchObject({
    state: "needs_rebuild",
    reason: "partial",
    rowCount: N,
    rowsWithSparse: 20,
  });
  expect(sparseCols(await stagedColumns(s))).toHaveLength(0);
  await stage.discardStaged(s.jobId, { config });
});

test("(g) re-sealed tampered sparse values rejected, no leftovers", async () => {
  const name = await tamper(await buildArchive("g.grks"));
  expect(await code(stg(name))).toBe("KS_E_SPARSE_INTEGRITY");
  expect(leftovers()).toEqual([]);
});

test("(h) integrity is checked before build comparison/strip", async () => {
  const name = await tamper(
    await buildArchive("h.grks", { sparse: { modelId: "other" } })
  );
  expect(await code(stg(name))).toBe("KS_E_SPARSE_INTEGRITY");
  expect(leftovers()).toEqual([]);
});

test("(i) golden v1.1 archive (25 rows, legacy hash) stages as v1_archive", async () => {
  // The fixture's manifest embedder.dimension (768) disagrees with its table
  // (dim 2), so only the manifest dimension is patched and re-sealed; the
  // v1.1 payload (25 rows, legacy 10-row id hash) is untouched.
  const dir = path.join(__dirname, "v11");
  const meta = JSON.parse(
    fs.readFileSync(path.join(dir, "golden-v1.meta.json"), "utf-8")
  );
  const w = path.join(staging(), "golden");
  fs.mkdirSync(w, { recursive: true });
  const t = path.join(w, "a.tar");
  await decryptFile(path.join(dir, "golden-v1.grks"), t, meta.passphrase, {
    config,
    stagingDir: staging(),
  });
  const x = path.join(w, "x");
  await extractArchive(t, x, { config });
  const mj = path.join(w, "m.json");
  await decryptFile(path.join(x, "manifest.enc"), mj, meta.passphrase, {
    config,
    stagingDir: staging(),
  });
  const manifest = JSON.parse(fs.readFileSync(mj, "utf-8"));
  expect(manifest.formatVersion).toBe(1);
  manifest.embedder.dimension = 2;
  await sealManifest(x, manifest);
  const name = await packEncrypt(x, "golden.grks");
  fs.rmSync(w, { recursive: true, force: true });
  const s = await stg(name);
  expect(s.manifest.rowCount).toBe(meta.rowCount);
  expect(s.sparse).toMatchObject({
    state: "needs_rebuild",
    reason: "v1_archive",
  });
  await stage.discardStaged(s.jobId, { config });
  expect(leftovers()).toEqual([]);
});

test("(j) W-11: v1-labelled manifest with sparse columns is stripped", async () => {
  const s = await stg(await buildArchive("j.grks", { v1: true }));
  expect(s.manifest.formatVersion).toBe(1);
  expect(s.sparse).toMatchObject({
    state: "needs_rebuild",
    reason: "v1_archive",
  });
  expect(sparseCols(await stagedColumns(s))).toHaveLength(0);
  await stage.discardStaged(s.jobId, { config });
});
