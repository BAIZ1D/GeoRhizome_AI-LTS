const fs = require("fs");
const path = require("path");

/**
 * Attachment context selection settings from `app_config.json` -> `attachments`.
 * The fallbacks below are used only when that file or a key is missing:
 * - enabled: true (selector runs unless explicitly `false`)
 * - safety_tokens: 300 (headroom on top of the compressor's 600 token reply buffer)
 * - chunk_chars: 500 (chunk size; keeps one law article in a single chunk)
 * - chunk_overlap_chars: 50 (overlap between neighbouring chunks of a page)
 * - temp_embed_min_pages: 20 (Tier 3 embeddings from this page count)
 * - temp_embed_min_tokens: 60000 (Tier 3 embeddings from this token count)
 * - max_chunks_per_doc: 4000 (DoS cap on chunks per attachment and rerank pool)
 * - pool_size: null (null -> reranker candidate width)
 * - min_score: null (no score floor)
 * - embed_timeout_ms: 60000 (Tier 3 embed budget)
 * - sidecar_dir: "server/storage/attachment-index" (Tier 3 index location)
 */
const FALLBACKS = Object.freeze({
  enabled: true,
  safety_tokens: 300,
  chunk_chars: 500,
  chunk_overlap_chars: 50,
  temp_embed_min_pages: 20,
  temp_embed_min_tokens: 60000,
  max_chunks_per_doc: 4000,
  pool_size: null,
  min_score: null,
  embed_timeout_ms: 60000,
  sidecar_dir: "server/storage/attachment-index",
});

const CONFIG_PATHS = [
  "/config/app_config.json",
  path.resolve(__dirname, "../../../../config/app_config.json"),
];

function readAppConfig() {
  for (const p of CONFIG_PATHS) {
    try {
      if (fs.existsSync(p)) return JSON.parse(fs.readFileSync(p, "utf8"));
    } catch (e) {
      console.warn(`[AttachmentContext] Could not read ${p}: ${e.message}`);
    }
  }
  return null;
}

function loadAttachmentConfig() {
  const block = readAppConfig()?.attachments;
  const merged = { ...FALLBACKS };
  if (block && typeof block === "object") {
    for (const key of Object.keys(FALLBACKS)) {
      if (block[key] !== undefined) merged[key] = block[key];
    }
  }
  return merged;
}

module.exports = { FALLBACKS, CONFIG_PATHS, loadAttachmentConfig };
