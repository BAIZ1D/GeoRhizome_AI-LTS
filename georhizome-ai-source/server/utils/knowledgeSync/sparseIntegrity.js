/**
 * Phase 14 (D-08): sparse digest + structural integrity for an imported /
 * exported LanceDB table. Streams batches (memory bounded: only a 64-hex
 * string per row is retained) with an explicit .limit(rowCount).
 *
 * Per-row hash = sha256(id "\n" | idx as UInt16 LE | values as Float32 LE);
 * digest = sha256 of the sorted per-row hashes joined by "\n" (order
 * independent). Endianness is explicit, never native typed-array memory.
 */
const crypto = require("crypto");
const { KnowledgeSyncError } = require("./errors");
const { sparseTypesOk } = require("../sparse/schema");
const { SPARSE_MAX_VOCAB } = require("../sparse/constants");

const fail = () =>
  new KnowledgeSyncError("KS_E_SPARSE_INTEGRITY", { phase: "sparse" });

// Arrow list cell (Vector, not Array) -> plain number[]; null -> null.
const toPlain = (cell) => (cell == null ? null : Array.from(cell));

function rowHash(id, idx, val) {
  const ib = Buffer.alloc(idx.length * 2);
  idx.forEach((v, i) => ib.writeUInt16LE(v, i * 2));
  const vb = Buffer.alloc(val.length * 4);
  val.forEach((v, i) => vb.writeFloatLE(v, i * 4));
  return crypto
    .createHash("sha256")
    .update(Buffer.from(`${id}\n`))
    .update(ib)
    .update(vb)
    .digest("hex");
}

/**
 * Single streamed pass. `check` (optional {vocabSize}) enables structural
 * validation, throwing KS_E_SPARSE_INTEGRITY. Returns {digest, nonNull}.
 */
async function scan(table, rowCount, check) {
  const hashes = [];
  let nonNull = 0;
  if (rowCount > 0) {
    for await (const batch of table
      .query()
      .select(["id", "sparse_idx", "sparse_val"])
      .limit(rowCount)) {
      const idCol = batch.getChild("id");
      const iCol = batch.getChild("sparse_idx");
      const vCol = batch.getChild("sparse_val");
      for (let r = 0; r < batch.numRows; r++) {
        const idx = toPlain(iCol.get(r));
        const val = toPlain(vCol.get(r));
        if (check) {
          if ((idx === null) !== (val === null)) throw fail();
          if (idx !== null) {
            nonNull++;
            if (idx.length !== val.length) throw fail();
            const cap = check.vocabSize ?? SPARSE_MAX_VOCAB;
            for (let k = 0; k < idx.length; k++) {
              if (k > 0 && idx[k] <= idx[k - 1]) throw fail();
              if (idx[k] >= cap) throw fail();
              if (!Number.isFinite(val[k])) throw fail();
            }
          }
        }
        hashes.push(rowHash(String(idCol.get(r)), idx || [], val || []));
      }
    }
  }
  hashes.sort();
  const digest = crypto
    .createHash("sha256")
    .update(hashes.join("\n"))
    .digest("hex");
  return { digest, nonNull };
}

async function computeSparseDigest(table, rowCount) {
  return (await scan(table, rowCount, null)).digest;
}

async function verifySparseIntegrity(table, sparseBlock, { rowCount }) {
  const schema = await table.schema();
  const names = new Set(schema.fields.map((f) => f.name));
  const hasCols = names.has("sparse_idx") && names.has("sparse_val");
  if (!hasCols) {
    if (sparseBlock.rowsWithSparse > 0) throw fail();
    return true;
  }
  if (!sparseTypesOk(schema)) throw fail();
  const { digest, nonNull } = await scan(table, rowCount, {
    vocabSize: sparseBlock.vocabSize ?? null,
  });
  if (nonNull !== sparseBlock.rowsWithSparse) throw fail();
  if (digest !== sparseBlock.digest) throw fail();
  return true;
}

module.exports = { computeSparseDigest, verifySparseIntegrity };
