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
const { decryptFile } = require("../../../utils/knowledgeSync/crypto");
const { extractArchive } = require("../../../utils/knowledgeSync/archive");
const { sha256File } = require("../../../utils/knowledgeSync/util");
const { makeArchiveKit } = require("../../__testhelpers__/sparseArchive");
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

const { mkRows, sealManifest, packEncrypt, buildArchive, tamper } =
  makeArchiveKit({ config, PW, N });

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
