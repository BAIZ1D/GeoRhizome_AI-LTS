// Pure helpers for the Japanese E2E driver. Node 18 built-ins only.

const JA_CHAR = /[぀-ゟ゠-ヿ一-鿿㐀-䶿]/u;

/** Share of non-space chars that are hiragana/katakana/kanji. */
export function jaRatio(text) {
  const chars = Array.from(String(text ?? "")).filter((c) => !/\s/u.test(c));
  if (chars.length === 0) return 0;
  return chars.filter((c) => JA_CHAR.test(c)).length / chars.length;
}

/** Nearest-rank percentile; empty input -> null. */
export function percentile(values, p) {
  if (!Array.isArray(values) || values.length === 0) return null;
  const sorted = [...values].sort((a, b) => a - b);
  const rank = Math.ceil((p / 100) * sorted.length);
  return sorted[Math.min(sorted.length, Math.max(1, rank)) - 1];
}

/** Parse SSE text into objects for each `data: {...}` line; skip malformed. */
export function parseSse(text) {
  const out = [];
  for (const line of String(text ?? "").split(/\r?\n/)) {
    if (!line.startsWith("data:")) continue;
    const payload = line.slice(5).trim();
    if (!payload) continue;
    try {
      const obj = JSON.parse(payload);
      if (obj && typeof obj === "object") out.push(obj);
    } catch {
      /* ignore malformed line */
    }
  }
  return out;
}

/** Remove reasoning: closed <think>..</think> blocks and a trailing unclosed <think>. */
export function stripThink(text) {
  return String(text ?? "")
    .replace(/<think>[\s\S]*?<\/think>/gi, "")
    .replace(/<think>[\s\S]*$/i, "")
    .trim();
}

/** Concatenate visible answer text from streamed chunks (reasoning stripped, as the UI hides it). */
export function answerText(chunks) {
  return stripThink(
    (chunks || [])
      .filter((c) => c && typeof c.textResponse === "string")
      .map((c) => c.textResponse)
      .join("")
  );
}

/** Check keyword, Japanese ratio and citations against manifest thresholds. */
export function assertGrounded({ chunks, manifest }) {
  const reasons = [];
  const text = answerText(chunks);
  const ratio = jaRatio(text);
  const closing = (chunks || []).filter((c) => c && c.close === true).pop();
  const sourceCount = Array.isArray(closing?.sources)
    ? closing.sources.length
    : 0;
  if ((chunks || []).some((c) => c && c.type === "abort"))
    reasons.push("abort chunk received");
  if (!text.includes(manifest.expectKeyword))
    reasons.push("expected keyword missing");
  if (ratio < manifest.minJaRatio) reasons.push("japanese ratio below minimum");
  if (sourceCount < manifest.minSources)
    reasons.push("insufficient citations");
  return { ok: reasons.length === 0, reasons, jaRatio: ratio, sourceCount };
}
