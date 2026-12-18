const { TokenManager } = require("../helpers/tiktoken");
const { selectAttachmentContext } = require("./index");
const { loadAttachmentConfig } = require("./config");
const { COMPRESSOR_BUFFER } = require("./budget");

const WRAPPER_TOKENS_PER_TEXT = 20; // "[CONTEXT i]:" / "[END CONTEXT i]" overhead
const MAX_PASSES = 4;

/**
 * Select attachment context against the assembled prompt (D1/D4).
 * `buildMessages(attachmentTexts)` must return the exact message array that
 * compressMessages would receive, so the compressor stays a pass-through.
 * If the assembled prompt still overshoots, fixedTokens grows by the overshoot
 * and selection re-runs, which drops the lowest-ranked chunks (Pitfall 1).
 */
async function selectForPrompt({
  files = [],
  query = "",
  window,
  buildMessages,
  cfg = loadAttachmentConfig(),
  selector = selectAttachmentContext,
  model,
} = {}) {
  const tm = new TokenManager(model);
  const safety = Number(cfg.safety_tokens) || 0;
  const base = tm.statsFrom(buildMessages([]));
  let fixedTokens = base + files.length * WRAPPER_TOKENS_PER_TEXT;
  let sel = { contextTexts: [], sources: [], notices: [] };
  const notices = new Set();
  for (let pass = 0; pass < MAX_PASSES; pass++) {
    sel = await selector({ files, query, window, fixedTokens, cfg });
    (sel.notices || []).forEach((n) => notices.add(n));
    const total = tm.statsFrom(buildMessages(sel.contextTexts));
    const over = total + COMPRESSOR_BUFFER + safety - window;
    if (over < 0 || !sel.contextTexts.length) break;
    fixedTokens += over + 1;
  }
  return { ...sel, notices: [...notices] };
}

module.exports = { selectForPrompt };
