/**
 * Phase 14 (D-07): the single place sparse columns are removed from a LanceDB
 * table. Path used: native `table.dropColumns()` (proven on List<Uint16> /
 * List<Float32> columns by sparseStrip.test.js against @lancedb/lancedb 0.15.0);
 * no streamed-rewrite fallback is needed.
 *
 * Operates ONLY on the connection passed in (a staged / copied table). Callers
 * must never hand it a connection to the live LanceDB tree.
 */
const { SPARSE_COLUMNS, hasSparseColumns } = require("../sparse/schema");

async function stripSparseColumns(conn, slug) {
  let table = await conn.openTable(slug);
  if (!(await hasSparseColumns(table))) return { stripped: false };

  const before = await table.countRows();
  await table.dropColumns([...SPARSE_COLUMNS]);

  table = await conn.openTable(slug);
  if (typeof table.checkoutLatest === "function") await table.checkoutLatest();
  const names = new Set((await table.schema()).fields.map((f) => f.name));
  if (SPARSE_COLUMNS.some((c) => names.has(c))) {
    throw new Error("sparse columns still present after strip");
  }
  const after = await table.countRows();
  if (after !== before) {
    throw new Error(`row count changed during strip (${before} -> ${after})`);
  }
  return { stripped: true };
}

module.exports = { stripSparseColumns };
