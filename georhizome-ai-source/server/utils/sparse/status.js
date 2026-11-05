/** sparseStatus (D4, IDX-05): on-demand filtered counts, never cached. */
const { hasSparseColumns } = require("./schema");

async function sparseStatus(table) {
  if (!table) return "missing";
  if (!(await hasSparseColumns(table))) return "missing";
  const total = await table.countRows();
  if (total === 0) return "missing";
  const withSparse = await table.countRows("sparse_idx IS NOT NULL");
  if (withSparse === 0) return "missing";
  const withoutSparse = await table.countRows("sparse_idx IS NULL");
  return withoutSparse === 0 ? "ready" : "partial";
}

/** {status,total,withSparse}; status agrees with sparseStatus. */
async function sparseCounts(table) {
  const empty = { status: "missing", total: 0, withSparse: 0 };
  if (!table) return empty;
  if (!(await hasSparseColumns(table))) {
    return { ...empty, total: await table.countRows() };
  }
  const total = await table.countRows();
  if (total === 0) return empty;
  const withSparse = await table.countRows("sparse_idx IS NOT NULL");
  if (withSparse === 0) return { status: "missing", total, withSparse };
  return {
    status: withSparse === total ? "ready" : "partial",
    total,
    withSparse,
  };
}

/** Mirrors lance performSimilaritySearch hybrid gating. */
function effectiveHybrid(workspaceHybrid, { hybridCfg, sparseCfg } = {}) {
  if (workspaceHybrid === false) return false;
  if (workspaceHybrid == null && !hybridCfg?.enabled) return false;
  return sparseCfg?.enabled === true;
}

module.exports = { sparseStatus, sparseCounts, effectiveHybrid };
