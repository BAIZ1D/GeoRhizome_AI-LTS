const fs = require("fs");
const os = require("os");
const path = require("path");
const lancedb = require("@lancedb/lancedb");
const {
  decryptFile,
  encryptFile,
} = require("../../utils/knowledgeSync/crypto");
const {
  extractArchive,
  packDirectory,
} = require("../../utils/knowledgeSync/archive");
const { buildManifest } = require("../../utils/knowledgeSync/manifest");
const {
  computeVectorIdHashFull,
  computeVectorIdHash,
} = require("../../utils/knowledgeSync/vectorIdHash");
const {
  computeSparseDigest,
} = require("../../utils/knowledgeSync/sparseIntegrity");
const { buildTypedTable } = require("../../utils/sparse/schema");
const { sha256File, listFiles } = require("../../utils/knowledgeSync/util");
const paths = require("../../utils/knowledgeSync/paths");

/** Builds v1/v2 sparse archives from scratch (no exporter dependency). */
function makeArchiveKit({ config, PW, N = 25 }) {
  const staging = () => paths.stagingRoot({ config });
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
    for (const rel of (await listFiles(x)).filter(
      (r) => r !== "manifest.enc"
    )) {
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

  return { N, mkRows, sealManifest, packEncrypt, buildArchive, tamper };
}

module.exports = { makeArchiveKit };
