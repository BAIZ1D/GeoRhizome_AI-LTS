const fs = require("fs");
const os = require("os");
const path = require("path");
const lancedb = require("@lancedb/lancedb");
const {
  computeVectorIdHash,
  computeVectorIdHashFull,
  computeIdHashFromArray,
} = require("../../../utils/knowledgeSync/vectorIdHash");

let dir;
let conn;
beforeEach(async () => {
  dir = fs.mkdtempSync(path.join(os.tmpdir(), "ks-vh-"));
  conn = await lancedb.connect(path.join(dir, "lancedb"));
});
afterEach(() => fs.rmSync(dir, { recursive: true, force: true }));

const rows = (n, changed) =>
  Array.from({ length: n }, (_, i) => ({
    id: i === changed ? "CHANGED" : `id${String(i).padStart(2, "0")}`,
    vector: [0.1 * i, 0.2],
  }));

describe("vector id hash", () => {
  it("legacy hash is pinned and ignores rows beyond the default scan cap", async () => {
    const a = await conn.createTable("a", rows(25));
    const b = await conn.createTable("b", rows(25, 20));
    const ha = await computeVectorIdHash(a);
    // Golden: sha256 of the sorted "\n"-joined first-10 ids (id00..id09).
    const expected = computeIdHashFromArray(
      Array.from({ length: 10 }, (_, i) => `id0${i}`)
    );
    expect(ha).toBe(expected);
    expect(ha).toBe(
      "28928eacd5503f4d0b6fc9ea8d07f774ae5d4ad082c59d29f17e73aa539b3f35"
    );
    expect(await computeVectorIdHash(b)).toBe(ha);
  });

  it("full hash covers every row", async () => {
    const a = await conn.createTable("a", rows(25));
    const b = await conn.createTable("b", rows(25, 20));
    const fa = await computeVectorIdHashFull(a, 25);
    expect(fa).toBe(computeIdHashFromArray(rows(25).map((r) => r.id)));
    expect(await computeVectorIdHashFull(b, 25)).not.toBe(fa);
  });
});
