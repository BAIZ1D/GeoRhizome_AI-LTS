const { selectAttachmentContext } = require("./index");
const { loadAttachmentConfig } = require("./config");

// Share of the window reserved for agent system prompt + history when the exact
// size is unavailable (RESEARCH Pattern 6).
const AGENT_FIXED_RESERVE = 0.25;

const block = (docs) =>
  "\n\n<attached_documents>\n" +
  docs
    .map(
      (doc, i) =>
        `<document name="${doc.name || `Document ${i + 1}`}">\n${doc.content}\n</document>`
    )
    .join("\n") +
  "\n</attached_documents>";

/**
 * Build the <attached_documents> block for agent chats. Parsed files go through
 * selectAttachmentContext (query = last user message); pinned docs stay whole.
 * @returns {Promise<string>}
 */
async function buildAgentDocumentContext({
  parsedFiles = [],
  pinnedDocs = [],
  query = "",
  window,
  selector = selectAttachmentContext,
  cfg = loadAttachmentConfig(),
} = {}) {
  const pinned = (pinnedDocs || []).map((doc) => ({
    name: doc.title || doc.metadata?.title || "Pinned Document",
    content: doc.pageContent,
  }));
  const files = (parsedFiles || []).map((doc) => ({
    name: doc.title || "Uploaded Document",
    filename: doc.filename,
    content: doc.pageContent,
  }));

  let attached = files;
  if (files.length && cfg.enabled !== false && Number(window) > 0) {
    const sel = await selector({
      files,
      query,
      window: Number(window),
      fixedTokens: Math.floor(Number(window) * AGENT_FIXED_RESERVE),
      cfg,
    });
    attached = sel.contextTexts.map((content, i) => ({
      name: sel.sources?.[i]?.title || files[i]?.name || "Uploaded Document",
      content,
    }));
  }
  const all = [...attached, ...pinned];
  return all.length ? block(all) : "";
}

module.exports = { buildAgentDocumentContext, AGENT_FIXED_RESERVE };
