const { loadAttachmentConfig } = require("./config");
const { computeBudget, countTokens, truncateToTokens } = require("./budget");
const { chunkFile, pageCount } = require("./chunker");
const { rankByBigram } = require("./lexical");
const rerankerClient = require("../rerankerClient");
const defaultVectorSearch = require("./vectorStore").vectorSearch;

const NOTICE = Object.freeze({
  HEAD_ONLY: "ATTACHMENT_HEAD_ONLY",
  EMBED_UNAVAILABLE: "ATTACHMENT_EMBED_UNAVAILABLE",
});

const fileName = (f) => f.name || f.filename || "attachment";
const label = (c) => `【${c.file} ${c.page}ページ】`;
const render = (c) => `${label(c)}\n${c.text}`;
const docOrder = (a, b) =>
  a.fileIdx - b.fileIdx || a.page - b.page || a.offset - b.offset;

function sourcesOf(files) {
  return files.map((f) => ({ title: fileName(f), chunkSource: "attachment" }));
}

/** Group rendered chunks into one context text per file (document order). */
function groupByFile(chunks) {
  const byFile = new Map();
  for (const c of chunks) {
    if (!byFile.has(c.fileIdx)) byFile.set(c.fileIdx, []);
    byFile.get(c.fileIdx).push(render(c));
  }
  return [...byFile.entries()]
    .sort((a, b) => a[0] - b[0])
    .map(([, texts]) => texts.join("\n\n"));
}

/** Leading chunks (document order) that fit the budget; D3 fallback. */
function headOfDocument(allChunks, files, budget) {
  const picked = [];
  let used = 0;
  for (const c of [...allChunks].sort(docOrder)) {
    const cost = countTokens(render(c));
    if (used + cost > budget) break;
    picked.push(c);
    used += cost;
  }
  if (picked.length) return groupByFile(picked);
  // Not even one chunk fits: hard token cut of the first file's start.
  const first = files.find((f) => (f.content || "").length);
  return first ? [truncateToTokens(first.content, budget)] : [];
}

async function selectAttachmentContext({
  files = [],
  query = "",
  window,
  fixedTokens = 0,
  vectorSearch = defaultVectorSearch,
  cfg = loadAttachmentConfig(),
} = {}) {
  const notices = [];
  const sources = sourcesOf(files);
  const budget = computeBudget({ window, fixedTokens, cfg });
  let allChunks = [];
  try {
    // Tier 1: everything fits -> whole text per file.
    const wholeTexts = files.map((f) => f.content || "");
    const totalTokens = wholeTexts.reduce((a, t) => a + countTokens(t), 0);
    if (totalTokens <= budget) {
      return {
        contextTexts: wholeTexts.filter((t) => t.length),
        sources,
        notices,
      };
    }

    // Chunk (capped per doc: T-22-02).
    for (let i = 0; i < files.length; i++) {
      const chunks = await chunkFile({
        file: fileName(files[i]),
        text: files[i].content || "",
        chunkChars: Number(cfg.chunk_chars),
        overlap: Number(cfg.chunk_overlap_chars),
        maxChunks: Number(cfg.max_chunks_per_doc),
      });
      chunks.forEach((c) => (c.fileIdx = i));
      allChunks = allChunks.concat(chunks);
    }

    const rr = rerankerClient.loadRerankerConfig();
    const cap = Number(cfg.max_chunks_per_doc);
    const poolSize = Math.min(
      cfg.pool_size ?? rerankerClient.resolveWideCount(rr, rr.final_top_k || 0),
      cap
    );

    // Tier 3 hook (22-02): embeddings-based pool for very large attachments.
    const pages = files.reduce((a, f) => a + pageCount(f.content || ""), 0);
    let pool = null;
    if (
      typeof vectorSearch === "function" &&
      (pages >= cfg.temp_embed_min_pages ||
        totalTokens >= cfg.temp_embed_min_tokens)
    ) {
      try {
        pool = await vectorSearch({
          query,
          files,
          chunks: allChunks,
          poolSize,
        });
        if (!Array.isArray(pool) || !pool.length) pool = null;
      } catch (e) {
        console.warn(`[AttachmentContext] vectorSearch failed: ${e.message}`);
      }
      if (!pool) notices.push(NOTICE.EMBED_UNAVAILABLE);
    }
    if (!pool) pool = rankByBigram(query, allChunks, poolSize);
    pool = pool.slice(0, poolSize);

    // Tier 2: rerank via :8001 (key `candidates`).
    const { results } = await rerankerClient.rerank({
      query,
      candidates: pool.map((c) => ({ id: c.id, text: c.text })),
      cfg: rr,
      label: "attachment",
    });
    if (!results) {
      notices.push(NOTICE.HEAD_ONLY);
      return {
        contextTexts: headOfDocument(allChunks, files, budget),
        sources,
        notices,
      };
    }

    const byId = new Map(pool.map((c) => [c.id, c]));
    const picked = [];
    let used = 0;
    for (const r of results) {
      const c = byId.get(String(r.id));
      if (!c) continue;
      if (cfg.min_score != null && Number(r.score) < Number(cfg.min_score))
        continue;
      const cost = countTokens(render(c)) + 2; // joiner newlines
      if (used + cost > budget) continue; // drop whole chunk, never cut one
      picked.push(c);
      used += cost;
    }
    if (!picked.length) {
      notices.push(NOTICE.HEAD_ONLY);
      return {
        contextTexts: headOfDocument(allChunks, files, budget),
        sources,
        notices,
      };
    }
    picked.sort(docOrder);
    return { contextTexts: groupByFile(picked), sources, notices };
  } catch (e) {
    console.warn(`[AttachmentContext] selection failed: ${e.message}`);
    if (!notices.includes(NOTICE.HEAD_ONLY)) notices.push(NOTICE.HEAD_ONLY);
    let contextTexts = [];
    try {
      contextTexts = headOfDocument(allChunks, files, budget);
    } catch {
      contextTexts = [];
    }
    return { contextTexts, sources, notices };
  }
}

module.exports = { selectAttachmentContext, NOTICE };
