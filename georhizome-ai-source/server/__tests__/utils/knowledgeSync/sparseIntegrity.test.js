const fs = require("fs");
const os = require("os");
const path = require("path");
const lancedb = require("@lancedb/lancedb");
const { buildTypedTable } = require("../../../utils/sparse/schema");
const {
  computeSparseDigest,
  verifySparseIntegrity,
} = require("../../../utils/knowledgeSync/sparseIntegrity");

let dir;
let conn;
beforeEach(async () => {
  dir = fs.mkdtempSync(path.join(os.tmpdir(), "ks-si-"));
  conn = await lancedb.connect(path.join(dir, "lancedb"));
});
afterEach(() => fs.rmSync(dir, { recursive: true, force: true }));

const mk = (n, over = {}) =>
  Array.from({ length: n }, (_, i) => ({
    id: `id${i}`,
    vector: [0.1 * i, 0.2],
    sparse_idx: [1, 2, 3 + i],
    sparse_val: [0.5, 0.25, 0.125],
    ...(over[i] || {}),
  }));
const make = async (name, rows) =>
  conn.createTable(name, buildTypedTable(rows));
const countNonNull = (rows) => rows.filter((r) => r.sparse_idx).length;
const block = async (t, rows, extra = {}) => ({
  buildState: "ready",
  modelId: "m",
  revision: "r",
  vocabSize: 1000,
  rowsWithSparse: countNonNull(rows),
  digest: await computeSparseDigest(t, rows.length),
  ...extra,
});
const code = async (p) => {
  try {
    await p;
  } catch (e) {
    return e.code;
  }
};

describe("sparse digest + integrity", () => {
  it("digest is stable, passes verify, and covers row 20 of 25", async () => {
    const rows = mk(25);
    const t = await make("a", rows);
    const d = await computeSparseDigest(t, 25);
    expect(d).toMatch(/^[0-9a-f]{64}$/);
    expect(await computeSparseDigest(t, 25)).toBe(d);
    expect(
      await verifySparseIntegrity(t, await block(t, rows), { rowCount: 25 })
    ).toBe(true);

    const altered = mk(25, { 20: { sparse_val: [0.5, 0.25, 0.5] } });
    const t2 = await make("b", altered);
    expect(await computeSparseDigest(t2, 25)).not.toBe(d);
    expect(
      await code(
        verifySparseIntegrity(t2, await block(t, rows), { rowCount: 25 })
      )
    ).toBe("KS_E_SPARSE_INTEGRITY");
  });

  it("digest is independent of row order", async () => {
    const rows = mk(15);
    const t1 = await make("a", rows);
    const t2 = await make("b", [...rows].reverse());
    expect(await computeSparseDigest(t1, 15)).toBe(
      await computeSparseDigest(t2, 15)
    );
  });

  it("partial table with null rows passes", async () => {
    const rows = mk(14, {
      3: { sparse_idx: null, sparse_val: null },
      12: { sparse_idx: null, sparse_val: null },
    });
    const t = await make("p", rows);
    expect(
      await verifySparseIntegrity(t, await block(t, rows), { rowCount: 14 })
    ).toBe(true);
  });

  it.each([
    ["descending indices", { 15: { sparse_idx: [5, 4, 3] } }],
    ["index >= vocabSize", { 15: { sparse_idx: [1, 2, 1000] } }],
    ["duplicate indices", { 15: { sparse_idx: [1, 1, 3] } }],
    ["NaN value", { 15: { sparse_val: [0.5, NaN, 0.1] } }],
    ["mismatched lengths", { 15: { sparse_val: [0.5, 0.25] } }],
    ["idx null but val set", { 15: { sparse_idx: null } }],
  ])("rejects %s", async (_n, over) => {
    const rows = mk(20, over);
    let t;
    try {
      t = await make("x", rows);
    } catch (_) {
      return; // arrow refused to build the malformed table: nothing to verify
    }
    const sp = await block(t, rows);
    expect(await code(verifySparseIntegrity(t, sp, { rowCount: 20 }))).toBe(
      "KS_E_SPARSE_INTEGRITY"
    );
  });

  it("rejects wrong rowsWithSparse", async () => {
    const rows = mk(20);
    const t = await make("w", rows);
    const sp = await block(t, rows, { rowsWithSparse: 19 });
    expect(await code(verifySparseIntegrity(t, sp, { rowCount: 20 }))).toBe(
      "KS_E_SPARSE_INTEGRITY"
    );
  });

  it("rejects missing columns when rowsWithSparse > 0", async () => {
    const t = await conn.createTable("d", [{ id: "a", vector: [0.1, 0.2] }]);
    const sp = {
      buildState: "ready",
      modelId: "m",
      revision: "r",
      vocabSize: 10,
      rowsWithSparse: 1,
      digest: "0".repeat(64),
    };
    expect(await code(verifySparseIntegrity(t, sp, { rowCount: 1 }))).toBe(
      "KS_E_SPARSE_INTEGRITY"
    );
  });
});
