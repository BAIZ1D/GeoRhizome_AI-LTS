/**
 * Phase 14 (D-06/D-09): pure sparse import classification, shared by stage.js
 * and preview.js (local and remote). `sparse` is advisory and separate from
 * compatibility/blocking.
 *
 * Precedence: v1 -> v1_archive; v2 mixed -> mixed; unknown -> unknown;
 * ready but modelId/revision differ from local (or local null) ->
 * build_mismatch; ready+match but rowsWithSparse < rowCount -> partial;
 * else ready.
 */
function classifySparse(manifest, localBuild) {
  const rowCount = manifest.rowCount;
  const mk = (state, reason, rowsWithSparse, build = null) => ({
    state,
    reason,
    rowCount,
    rowsWithSparse,
    build,
  });
  const sp = manifest.formatVersion === 2 ? manifest.sparse : null;
  if (!sp) return mk("needs_rebuild", "v1_archive", 0);
  const rws = sp.rowsWithSparse;
  if (sp.buildState === "mixed") return mk("needs_rebuild", "mixed", rws);
  if (sp.buildState !== "ready") return mk("needs_rebuild", "unknown", rws);
  const local = localBuild || {};
  if (
    !local.modelId ||
    !local.revision ||
    local.modelId !== sp.modelId ||
    local.revision !== sp.revision
  )
    return mk("needs_rebuild", "build_mismatch", rws);
  if (rws < rowCount) return mk("needs_rebuild", "partial", rws);
  return mk("ready", null, rws, {
    modelId: sp.modelId,
    revision: sp.revision,
    vocabSize: sp.vocabSize,
    state: "ready",
  });
}

/** API-facing subset: internal build identity is omitted. */
function publicSparse(sparse) {
  if (!sparse) return null;
  const { state, reason, rowCount, rowsWithSparse } = sparse;
  return { state, reason, rowCount, rowsWithSparse };
}

module.exports = { classifySparse, publicSparse };
