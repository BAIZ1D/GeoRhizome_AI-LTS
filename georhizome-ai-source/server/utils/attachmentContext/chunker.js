const { TextSplitter } = require("../TextSplitter");

const PAGE_MARKER = /<!--\s*Page\s+(\d+)\s*-->/gi;

/** Number of `<!-- Page N -->` markers (0 for plain text). */
function pageCount(text = "") {
  return (String(text).match(PAGE_MARKER) || []).length;
}

/** Split into [{page, text}] on page markers; marker-less text is one page. */
function splitPages(text = "") {
  const src = String(text);
  const markers = [...src.matchAll(PAGE_MARKER)];
  if (!markers.length) return [{ page: 1, text: src }];
  const pages = [];
  const lead = src.slice(0, markers[0].index);
  if (lead.trim()) pages.push({ page: 1, text: lead });
  markers.forEach((m, i) => {
    const start = m.index + m[0].length;
    const end = i + 1 < markers.length ? markers[i + 1].index : src.length;
    pages.push({ page: Number(m[1]), text: src.slice(start, end) });
  });
  return pages;
}

/**
 * Page-aware chunking. Chunk = {id, file, page, offset, text}; the page lives in
 * metadata (not in the text) because the embedder strips HTML comments.
 * @returns {Promise<object[]>} chunks in document order, capped at maxChunks
 */
async function chunkFile({
  file,
  text,
  chunkChars = 500,
  overlap = 50,
  maxChunks = 4000,
}) {
  const splitter = new TextSplitter({
    chunkSize: chunkChars,
    chunkOverlap: overlap,
  });
  const chunks = [];
  for (const page of splitPages(text)) {
    if (!page.text.trim()) continue;
    const bodies = await splitter.splitText(page.text);
    let cursor = 0;
    for (const body of bodies) {
      if (!body || !body.trim()) continue;
      const found = page.text.indexOf(body, cursor);
      const offset = found >= 0 ? found : cursor;
      cursor = offset + 1;
      chunks.push({
        id: `${file}#${page.page}#${offset}`,
        file,
        page: page.page,
        offset,
        text: body,
      });
      if (chunks.length >= maxChunks) return chunks;
    }
  }
  return chunks;
}

module.exports = { pageCount, splitPages, chunkFile };
