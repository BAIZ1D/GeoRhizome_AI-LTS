const {
  mergeEncodeMeta,
  mergeMetaSequence,
  readBuild,
  writeBuild,
} = require("../knowledgeSync/sparseBuild");

/**
 * Persist the workspace sparse build record after a successful write
 * (Phase 14 D-01..D-03). Identity comes only from encode `onMeta` metas.
 * Never call on failure paths; throws propagate to the caller's failure path.
 * @param {string} slug workspace slug (== LanceDB table name)
 * @param {Array<object>} metas collected onMeta payloads
 * @param {{hadSparseBefore:boolean, prisma?:object}} opts
 */
async function recordSparseBuild(
  slug,
  metas,
  { hadSparseBefore, prisma } = {}
) {
  const client = prisma || require("../prisma");
  const prior = await readBuild(slug, client);
  const seq = mergeMetaSequence(metas);
  let next = mergeEncodeMeta(prior, seq.meta, { hadSparseBefore });
  if (seq.mixed && next.state === "ready") next = { ...next, state: "mixed" };
  await writeBuild(client, slug, next);
  return next;
}

module.exports = { recordSparseBuild };
