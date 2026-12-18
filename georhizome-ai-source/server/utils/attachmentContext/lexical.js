/** Dependency-free lexical prefilter: CJK bigrams + ASCII words. */

function features(text = "") {
  const set = new Set();
  const lower = String(text).toLowerCase();
  const words = lower.match(/[a-z0-9_]+/g) || [];
  for (const w of words) set.add(`w:${w}`);
  const runs = lower.match(/[぀-ヿ㐀-䶿一-鿿豈-﫿ｦ-ﾟ]+/g);
  for (const run of runs || []) {
    if (run.length === 1) set.add(`c:${run}`);
    for (let i = 0; i < run.length - 1; i++)
      set.add(`c:${run.slice(i, i + 2)}`);
  }
  return set;
}

/**
 * Top `n` chunks by feature overlap with the query. Ties keep document order
 * (stable sort). Returns chunks in rank order.
 */
function rankByBigram(query, chunks = [], n = chunks.length) {
  const q = features(query);
  const scored = chunks.map((chunk, i) => {
    let score = 0;
    for (const f of features(chunk.text)) if (q.has(f)) score++;
    return { chunk, score, i };
  });
  scored.sort((a, b) => b.score - a.score || a.i - b.i);
  return scored.slice(0, Math.max(0, n)).map((s) => s.chunk);
}

module.exports = { features, rankByBigram };
