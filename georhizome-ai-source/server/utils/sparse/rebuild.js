/**
 * Sparse backfill engine (Phase 13, UX-01).
 * Header stripping mirrors TextSplitter.stringifyHeader: an optional embedder
 * prefix, then `<document_metadata>\n...</document_metadata>\n\n`, then body.
 */
const OPEN = "<document_metadata>\n";
const CLOSE = "</document_metadata>\n\n";

/** Remove the upload-time chunk header (and any embedder prefix before it). */
function stripHeader(text) {
  if (typeof text !== "string") return "";
  const start = text.indexOf(OPEN);
  if (start === -1) return text;
  const end = text.indexOf(CLOSE, start + OPEN.length);
  if (end === -1) return text;
  return text.slice(end + CLOSE.length);
}

module.exports = { stripHeader };
