const fs = require("fs");
const path = require("path");
const crypto = require("crypto");
const { default: slugify } = require("slugify");
const { loadAttachmentConfig } = require("./config");
const { chunkFile, pageCount } = require("./chunker");

/**
 * Tier 3 temp embeddings (D1/D2): one JSON sidecar per parsed file under
 * `attachments.sidecar_dir`. Isolated from the workspace vector DB.
 */

function storageRoot() {
  return process.env.NODE_ENV === "development" || !process.env.STORAGE_DIR
    ? path.resolve(__dirname, "../../storage")
    : path.resolve(process.env.STORAGE_DIR);
}

/** Resolve the sidecar directory; relative values map under the storage root. */
function sidecarDir(cfg = loadAttachmentConfig()) {
  const dir = String(cfg.sidecar_dir || "server/storage/attachment-index");
  if (path.isAbsolute(dir)) return path.resolve(dir);
  return path.resolve(
    storageRoot(),
    dir.replace(/^server[\\/]storage[\\/]/, "")
  );
}

/** Contained sidecar path for an uploaded filename (T-22-04). */
function sidecarPath(filename, cfg = loadAttachmentConfig()) {
  const dir = sidecarDir(cfg);
  const key = slugify(path.basename(String(filename || ""))) || "attachment";
  const full = path.resolve(dir, `${key}.json`);
  if (full !== dir && !full.startsWith(dir + path.sep)) {
    return path.join(
      dir,
      `${crypto.createHash("sha1").update(key).digest("hex")}.json`
    );
  }
  return full;
}

function getEmbedder() {
  const { getEmbeddingEngineSelection } = require("../helpers");
  return getEmbeddingEngineSelection();
}

function withTimeout(promise, ms) {
  let timer;
  const timeout = new Promise((_, reject) => {
    timer = setTimeout(() => reject(new Error("embed timeout")), ms);
  });
  return Promise.race([promise, timeout]).finally(() => clearTimeout(timer));
}

function configHash(cfg, embedder) {
  return crypto
    .createHash("sha256")
    .update(
      JSON.stringify([
        cfg.chunk_chars,
        cfg.chunk_overlap_chars,
        embedder?.model || "",
        embedder?.dimension || 0,
      ])
    )
    .digest("hex");
}

function cosine(a, b) {
  let dot = 0;
  let na = 0;
  let nb = 0;
  const n = Math.min(a.length, b.length);
  for (let i = 0; i < n; i++) {
    dot += a[i] * b[i];
    na += a[i] * a[i];
    nb += b[i] * b[i];
  }
  return na && nb ? dot / Math.sqrt(na * nb) : 0;
}

function load(filename, cfg = loadAttachmentConfig()) {
  try {
    const p = sidecarPath(filename, cfg);
    if (!fs.existsSync(p)) return null;
    const data = JSON.parse(fs.readFileSync(p, "utf8"));
    if (!Array.isArray(data?.chunks) || !Array.isArray(data?.vectors))
      return null;
    return data;
  } catch {
    return null;
  }
}

/**
 * Embed chunks and write the sidecar. Returns the sidecar object or null
 * (embedder down / timeout / bad output) - never throws.
 */
async function build(filename, chunks = [], cfg = loadAttachmentConfig()) {
  try {
    const capped = chunks.slice(0, Number(cfg.max_chunks_per_doc) || 4000);
    if (!capped.length) return null;
    const embedder = getEmbedder();
    const vectors = await withTimeout(
      embedder.embedChunks(capped.map((c) => c.text)),
      Number(cfg.embed_timeout_ms) || 60000
    );
    if (!Array.isArray(vectors) || vectors.length !== capped.length)
      return null;
    const data = {
      configHash: configHash(cfg, embedder),
      model: embedder.model || null,
      dimension: vectors[0]?.length || 0,
      chunks: capped.map((c) => ({
        id: c.id,
        page: c.page,
        offset: c.offset,
        text: c.text,
      })),
      vectors,
    };
    const p = sidecarPath(filename, cfg);
    fs.mkdirSync(path.dirname(p), { recursive: true });
    const tmp = `${p}.${process.pid}.tmp`;
    fs.writeFileSync(tmp, JSON.stringify(data));
    fs.renameSync(tmp, p);
    return data;
  } catch (e) {
    console.warn(`[AttachmentContext] sidecar build failed: ${e.message}`);
    return null;
  }
}

/** Load a valid sidecar or lazily build it from `chunks`. */
async function ensure(filename, chunks, cfg = loadAttachmentConfig()) {
  const existing = load(filename, cfg);
  if (existing) {
    let embedder = null;
    try {
      embedder = getEmbedder();
    } catch {
      /* fall through: treat as valid when engine can't be inspected */
    }
    if (!embedder || existing.configHash === configHash(cfg, embedder))
      return existing;
  }
  return build(filename, chunks, cfg);
}

/** Cosine top-n over a sidecar. Returns [{id,page,offset,text,score}] or null. */
async function search(
  filename,
  query,
  n,
  { chunks = [], cfg = loadAttachmentConfig() } = {}
) {
  const data = await ensure(filename, chunks, cfg);
  if (!data) return null;
  try {
    const qv = await withTimeout(
      getEmbedder().embedTextInput(query),
      Number(cfg.embed_timeout_ms) || 60000
    );
    if (!Array.isArray(qv) || !qv.length) return null;
    return data.chunks
      .map((c, i) => ({ ...c, score: cosine(qv, data.vectors[i]) }))
      .sort((a, b) => b.score - a.score)
      .slice(0, n);
  } catch (e) {
    console.warn(`[AttachmentContext] sidecar search failed: ${e.message}`);
    return null;
  }
}

/** Default Tier 3 hook for selectAttachmentContext. Null -> lexical fallback. */
async function vectorSearch(
  { query, files = [], chunks = [], poolSize },
  cfg = loadAttachmentConfig()
) {
  const merged = [];
  for (let i = 0; i < files.length; i++) {
    const f = files[i];
    const key = f.filename || f.name;
    if (!key) return null;
    const fileChunks = chunks.filter((c) => c.fileIdx === i);
    const hits = await search(key, query, poolSize, {
      chunks: fileChunks,
      cfg,
    });
    if (!hits) return null;
    const byId = new Map(fileChunks.map((c) => [c.id, c]));
    for (const h of hits) {
      const orig = byId.get(h.id);
      merged.push({
        ...(orig || { ...h, file: key }),
        fileIdx: i,
        score: h.score,
      });
    }
  }
  return merged.sort((a, b) => b.score - a.score).slice(0, poolSize);
}

/** True when a document is large enough for Tier 3 temp embeddings. */
function shouldEmbed({ pages = 0, tokens = 0 }, cfg = loadAttachmentConfig()) {
  return (
    pages >= Number(cfg.temp_embed_min_pages) ||
    tokens >= Number(cfg.temp_embed_min_tokens)
  );
}

/**
 * Parse-time build (fire-and-forget safe: never throws). Skips small docs.
 */
async function buildForDocument(
  filename,
  text,
  tokens = 0,
  cfg = loadAttachmentConfig()
) {
  try {
    if (cfg.enabled === false) return null;
    if (!shouldEmbed({ pages: pageCount(text), tokens }, cfg)) return null;
    const chunks = await chunkFile({
      file: filename,
      text,
      chunkChars: Number(cfg.chunk_chars),
      overlap: Number(cfg.chunk_overlap_chars),
      maxChunks: Number(cfg.max_chunks_per_doc),
    });
    return await build(filename, chunks, cfg);
  } catch (e) {
    console.warn(`[AttachmentContext] parse-time build failed: ${e.message}`);
    return null;
  }
}

/** Idempotent delete. */
function remove(filename, cfg = loadAttachmentConfig()) {
  try {
    fs.rmSync(sidecarPath(filename, cfg), { force: true });
  } catch (e) {
    console.warn(`[AttachmentContext] sidecar remove failed: ${e.message}`);
  }
}

/** Delete sidecars whose key is not derived from a known parsed filename. */
function prune(knownFilenames = [], cfg = loadAttachmentConfig()) {
  let removed = 0;
  try {
    const dir = sidecarDir(cfg);
    if (!fs.existsSync(dir)) return 0;
    const keep = new Set(
      [...knownFilenames].map((f) => path.basename(sidecarPath(f, cfg)))
    );
    for (const name of fs.readdirSync(dir)) {
      if (keep.has(name)) continue;
      fs.rmSync(path.join(dir, name), { force: true });
      removed++;
    }
  } catch (e) {
    console.warn(`[AttachmentContext] sidecar prune failed: ${e.message}`);
  }
  return removed;
}

module.exports = {
  sidecarDir,
  sidecarPath,
  configHash,
  cosine,
  load,
  build,
  ensure,
  search,
  vectorSearch,
  shouldEmbed,
  buildForDocument,
  remove,
  prune,
};
