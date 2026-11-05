/* eslint-env jest */
const fs = require("fs");
const os = require("os");
const path = require("path");
const lancedb = require("@lancedb/lancedb");
const {
  buildTypedTable,
  ensureSparseColumns,
} = require("../../../utils/sparse/schema");
const { sparseStatus } = require("../../../utils/sparse/status");

let tmp, db;
const vec = () => [0.1, 0.2, 0.3, 0.4];
const row = (id, sp) => ({
  id,
  content_hash: `h${id}`,
  vector: vec(),
  sparse_idx: sp ? [1] : null,
  sparse_val: sp ? [1] : null,
});

beforeAll(async () => {
  tmp = fs.mkdtempSync(path.join(os.tmpdir(), "sparse-status-"));
  db = await lancedb.connect(tmp);
});
afterAll(() => fs.rmSync(tmp, { recursive: true, force: true }));

test("null/undefined table -> missing", async () => {
  expect(await sparseStatus(null)).toBe("missing");
  expect(await sparseStatus(undefined)).toBe("missing");
});

test("dense-only table -> missing", async () => {
  const t = await db.createTable("dense", [
    { id: "1", content_hash: "h", vector: vec() },
  ]);
  expect(await sparseStatus(t)).toBe("missing");
});

test("legacy upgraded (all null) -> missing", async () => {
  await db.createTable("leg", [{ id: "1", content_hash: "h", vector: vec() }]);
  const t = await ensureSparseColumns(db, "leg");
  expect(await sparseStatus(t)).toBe("missing");
});

test("partial, ready, no caching, total count unchanged", async () => {
  const t = await db.createTable(
    "p",
    buildTypedTable([row("1", true), row("2", false)])
  );
  expect(await sparseStatus(t)).toBe("partial");
  expect(await t.countRows()).toBe(2);
  const r = await db.createTable(
    "r",
    buildTypedTable([row("1", true), row("2", true)])
  );
  expect(await sparseStatus(r)).toBe("ready");
  expect(await r.countRows()).toBe(2);

  const c = await db.createTable("c", buildTypedTable([row("1", true)]));
  expect(await sparseStatus(c)).toBe("ready");
  await c.add([row("2", false)]);
  expect(await sparseStatus(c)).toBe("partial");
});

test("empty table with sparse columns -> missing", async () => {
  const t = await db.createTable("e", buildTypedTable([row("1", true)]));
  await t.delete("id = '1'");
  expect(await sparseStatus(t)).toBe("missing");
});

describe("sparseCounts / effectiveHybrid", () => {
  const {
    sparseCounts,
    effectiveHybrid,
  } = require("../../../utils/sparse/status");

  test("null table", async () => {
    expect(await sparseCounts(null)).toEqual({
      status: "missing",
      total: 0,
      withSparse: 0,
    });
  });

  test("partial/ready counts agree with sparseStatus", async () => {
    const p = await db.createTable(
      "cnt_p",
      buildTypedTable([row("1", true), row("2", false), row("3", false)])
    );
    expect(await sparseCounts(p)).toEqual({
      status: "partial",
      total: 3,
      withSparse: 1,
    });
    const r = await db.createTable("cnt_r", buildTypedTable([row("1", true)]));
    expect(await sparseCounts(r)).toEqual({
      status: "ready",
      total: 1,
      withSparse: 1,
    });
    const d = await db.createTable("cnt_d", [
      { id: "1", content_hash: "h", vector: vec() },
    ]);
    expect((await sparseCounts(d)).status).toBe(await sparseStatus(d));
  });

  test("effectiveHybrid truth table", () => {
    const on = { hybridCfg: { enabled: true }, sparseCfg: { enabled: true } };
    const hOff = {
      hybridCfg: { enabled: false },
      sparseCfg: { enabled: true },
    };
    const sOff = {
      hybridCfg: { enabled: true },
      sparseCfg: { enabled: false },
    };
    expect(effectiveHybrid(false, on)).toBe(false);
    expect(effectiveHybrid(null, on)).toBe(true);
    expect(effectiveHybrid(undefined, hOff)).toBe(false);
    expect(effectiveHybrid(true, hOff)).toBe(true);
    expect(effectiveHybrid(true, sOff)).toBe(false);
    expect(effectiveHybrid(null, sOff)).toBe(false);
  });
});
