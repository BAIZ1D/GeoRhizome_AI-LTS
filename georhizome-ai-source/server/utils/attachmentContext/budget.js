const { TokenManager } = require("../helpers/tiktoken");
const { FALLBACKS } = require("./config");

/**
 * Reply reserve used by messageArrayCompressor (`tokenBuffer = 600` in
 * utils/helpers/chat/index.js). The compressor passes a prompt through only when
 * statsFrom(messages) + 600 < promptWindowLimit(), so selection must stay below that.
 */
const COMPRESSOR_BUFFER = 600;

let tokenManager = null;
function getTokenManager() {
  if (!tokenManager) tokenManager = new TokenManager();
  return tokenManager;
}

/** Token count with the same counter the compressor uses. */
function countTokens(text = "") {
  return getTokenManager().countFromString(text);
}

/**
 * Tokens available for attachment text:
 * window - fixed prompt tokens - compressor buffer - safety. Never negative.
 */
function computeBudget({ window, fixedTokens = 0, cfg = {} } = {}) {
  const safety = Number.isFinite(Number(cfg.safety_tokens))
    ? Number(cfg.safety_tokens)
    : FALLBACKS.safety_tokens;
  const budget =
    Number(window) - Number(fixedTokens) - COMPRESSOR_BUFFER - safety;
  return Number.isFinite(budget) ? Math.max(0, Math.floor(budget)) : 0;
}

/** Truncate text to at most `maxTokens` tokens (last resort only). */
function truncateToTokens(text, maxTokens) {
  const tm = getTokenManager();
  const tokens = tm.tokensFromString(text);
  if (tokens.length <= maxTokens) return text;
  return tm.bytesFromTokens(tokens.slice(0, Math.max(0, maxTokens)));
}

module.exports = {
  COMPRESSOR_BUFFER,
  countTokens,
  computeBudget,
  truncateToTokens,
};
