const fs = require("fs");
const os = require("os");
const path = require("path");
const lancedb = require("@lancedb/lancedb");
const {
  buildTypedTable,
  hasSparseColumns,
} = require("../../../utils/sparse/schema");
const {
  stripSparseColumns,
} = require("../../../utils/knowledgeSync/sparseStrip");

let dir;
let conn;
beforeEach(async () => {
  dir = fs.mkdtempSync(path.join(os.tmpdir(), "ks-strip-"));
  conn = await lancedb.connect(path.join(dir, "lancedb"));
});
afterEach(() => fs.rmSync(dir, { recursive: true, force: true }));

const rows = (n) =>
  Array.from({ length: n }, (_, i) => ({
    id: `id${i}`,
    vector: [0.1 * i, 0.2],
    text: `t${i}`,
    sparse_idx: i % 5 === 0 ? null : [1, 2, 3 + i],
    sparse_val: i % 5 === 0 ? null : [0.5, 0.25, 0.125],
  }));

describe("stripSparseColumns (native dropColumns path)", () => {
  it("drops sparse columns, keeps 25 rows and ids", async () => {
    await conn.createTable("ws", buildTypedTable(rows(25)));
    const t = await conn.openTable("ws");
    expect(await hasSparseColumns(t)).toBe(true);

    expect(await stripSparseColumns(conn, "ws")).toEqual({ stripped: true });

    const after = await conn.openTable("ws");
    expect(await hasSparseColumns(after)).toBe(false);
    const names = (await after.schema()).fields.map((f) => f.name);
    expect(names).not.toContain("sparse_idx");
    expect(names).not.toContain("sparse_val");
    expect(await after.countRows()).toBe(25);
    const got = await after.query().select(["id"]).limit(25).toArray();
    expect(got.map((r) => r.id).sort()).toEqual(
      rows(25)
        .map((r) => r.id)
        .sort()
    );
  });

  it("returns stripped:false for a dense-only table", async () => {
    await conn.createTable("dense", [
      { id: "a", vector: [0.1, 0.2], text: "x" },
    ]);
    expect(await stripSparseColumns(conn, "dense")).toEqual({
      stripped: false,
    });
  });

  it("records the arrow cell accessor shape for List<Uint16> (RESEARCH A3)", async () => {
    await conn.createTable("ws", buildTypedTable(rows(12)));
    const t = await conn.openTable("ws");
    const out = await t
      .query()
      .select(["id", "sparse_idx", "sparse_val"])
      .limit(12)
      .toArray();
    const row = out.find((r) => r.id === "id1");
    const cell = row.sparse_idx;
    // Row-object access yields an Arrow Vector (not a plain Array); use
    // Array.from(cell) to get numbers.
    expect(Array.isArray(cell)).toBe(false);
    expect(typeof cell.length).toBe("number");
    expect(Array.from(cell)).toEqual([1, 2, 4]);
    expect(Array.from(row.sparse_val)).toEqual([0.5, 0.25, 0.125]);
    expect(out.find((r) => r.id === "id0").sparse_idx).toBeNull();
  });
});
