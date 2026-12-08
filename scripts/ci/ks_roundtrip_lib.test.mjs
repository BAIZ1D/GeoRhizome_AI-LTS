import test from "node:test";
import assert from "node:assert/strict";
import {
  PROD_CATALOG_PREFIX,
  ciNames,
  selectCiReleases,
  prodSnapshot,
  docTitles,
  sourceTitles,
  compareRoundtrip,
} from "./ks_roundtrip_lib.mjs";

test("ciNames: unique, isolated from production and workspace tag shapes", () => {
  const a = ciNames({ runId: "123", attempt: "2" });
  assert.equal(a.catalogPrefix, "ks-ci-123-2-catalog-");
  assert.equal(a.catalogReleaseTag, "ks-ci-123-2-catalog-0001");
  assert.equal(a.probeTag, "ks-ci-123-2-probe");
  assert.match(a.workspaceName, /^ks-ci-123-2$/);
  assert.ok(!a.catalogPrefix.startsWith(PROD_CATALOG_PREFIX));
  assert.ok(!PROD_CATALOG_PREFIX.startsWith(a.catalogPrefix));
  assert.doesNotMatch(a.catalogReleaseTag, /^ks-[0-9a-f]{8}-v\d+$/);
  assert.notDeepEqual(a, ciNames({ runId: "123", attempt: "3" }));
});

test("ciNames: refuses non-numeric ids (no tag injection)", () => {
  assert.throws(() => ciNames({ runId: "", attempt: "1" }));
  assert.throws(() => ciNames({ runId: "1/../x", attempt: "1" }));
  assert.throws(() => ciNames({ runId: "1", attempt: "a" }));
});

const rel = (tag, extra = {}) => ({ id: tag.length, tag_name: tag, draft: false, assets: [], ...extra });

test("selectCiReleases: only CI prefix, probe and this run's workspace rid", () => {
  const n = ciNames({ runId: "9", attempt: "1" });
  const all = [
    rel("ks-catalog-0005"),
    rel("ks-3f43babd-v3"),
    rel("ks-ci-9-1-catalog-0001"),
    rel("ks-ci-9-1-catalog-0002", { draft: true }),
    rel("ks-ci-9-1-probe"),
    rel("ks-ci-8-1-catalog-0001"),
    rel("ks-abcdef12-v1"),
    rel("ks-abcdef12-v2"),
    rel("ks-abcdef12-v1x"),
  ];
  const got = selectCiReleases(all, { names: n, rid: "abcdef12" }).map((r) => r.tag_name);
  assert.deepEqual(got.sort(), [
    "ks-abcdef12-v1",
    "ks-abcdef12-v2",
    "ks-ci-9-1-catalog-0001",
    "ks-ci-9-1-catalog-0002",
    "ks-ci-9-1-probe",
  ]);
  const noRid = selectCiReleases(all, { names: n, rid: null }).map((r) => r.tag_name);
  assert.ok(!noRid.some((t) => t.startsWith("ks-abcdef12")));
});

test("selectCiReleases: never selects a production-catalog or foreign workspace tag", () => {
  const n = ciNames({ runId: "9", attempt: "1" });
  for (const rid of ["3f43babd", "ZZZ", "", "3f43babd-v", ".*"]) {
    const got = selectCiReleases([rel("ks-catalog-0005"), rel("ks-3f43babd-v3")], {
      names: n,
      rid: rid === "3f43babd" ? null : rid,
    });
    assert.deepEqual(got, []);
  }
});

test("prodSnapshot: everything outside CI names, stable order, asset fingerprints", () => {
  const n = ciNames({ runId: "9", attempt: "1" });
  const all = [
    rel("ks-ci-9-1-catalog-0001"),
    rel("ks-catalog-0005", { assets: [{ name: "catalog.bin", size: 3, updated_at: "t1" }] }),
    rel("ks-3f43babd-v3", { assets: [{ name: "b", size: 1, updated_at: "t" }, { name: "a", size: 2, updated_at: "t" }] }),
  ];
  const s = prodSnapshot(all, { names: n, rid: null });
  assert.deepEqual(s.map((x) => x.tag), ["ks-3f43babd-v3", "ks-catalog-0005"]);
  assert.deepEqual(s[0].assets.map((a) => a.name), ["a", "b"]);
  const changed = prodSnapshot(
    [all[1], { ...all[2], assets: [{ name: "a", size: 9, updated_at: "t2" }] }],
    { names: n, rid: null }
  );
  assert.notDeepEqual(s, changed);
});

test("docTitles / sourceTitles extract sorted titles", () => {
  const ws = {
    documents: [
      { metadata: JSON.stringify({ title: "b.pdf" }) },
      { metadata: { title: "a.pdf" } },
    ],
  };
  assert.deepEqual(docTitles(ws), ["a.pdf", "b.pdf"]);
  assert.deepEqual(docTitles(null), []);
  const chunks = [{ textResponse: "x" }, { close: true, sources: [{ title: "a.pdf" }, { title: "a.pdf" }] }];
  assert.deepEqual(sourceTitles(chunks), ["a.pdf"]);
});

const manifest = { expectKeyword: "猫", minJaRatio: 0.4, minSources: 1 };
const goodChunks = [
  { textResponse: "語り手は猫です。" },
  { close: true, sources: [{ title: "ja_scan.pdf", text: "吾輩は猫である。" }] },
];
const state = (o = {}) => ({
  docTitles: ["ja_scan.pdf"],
  vectorCount: 7,
  chunks: goodChunks,
  ...o,
});

test("compareRoundtrip: identical state passes", () => {
  const r = compareRoundtrip(state(), state(), manifest);
  assert.equal(r.ok, true, JSON.stringify(r.reasons));
});

test("compareRoundtrip: each divergence is a named failure", () => {
  const cases = [
    [{ docTitles: [] }, /documents differ/],
    [{ docTitles: ["other.pdf"] }, /documents differ/],
    [{ vectorCount: 6 }, /vector count differs/],
    [{ vectorCount: 0 }, /vector count/],
    [{ chunks: [{ textResponse: "犬です。" }, { close: true, sources: [{ title: "ja_scan.pdf" }] }] }, /not grounded/],
    [{ chunks: [{ textResponse: "語り手は猫です。" }, { close: true, sources: [] }] }, /not grounded|sources differ/],
    [{ chunks: [{ textResponse: "語り手は猫です。" }, { close: true, sources: [{ title: "zzz.pdf" }] }] }, /sources differ/],
  ];
  for (const [patch, re] of cases) {
    const r = compareRoundtrip(state(), state(patch), manifest);
    assert.equal(r.ok, false, JSON.stringify(patch));
    assert.ok(r.reasons.some((x) => re.test(x)), `${JSON.stringify(patch)} -> ${r.reasons}`);
  }
});

test("compareRoundtrip: an empty baseline can never pass", () => {
  const empty = state({ docTitles: [], vectorCount: 0 });
  assert.equal(compareRoundtrip(empty, empty, manifest).ok, false);
});

test("compareRoundtrip: same titles but different source text fails", () => {
  const other = [
    { textResponse: "語り手は猫です。" },
    { close: true, sources: [{ title: "ja_scan.pdf", text: "別の本文" }] },
  ];
  const r = compareRoundtrip(state(), state({ chunks: other }), manifest);
  assert.equal(r.ok, false);
  assert.ok(r.reasons.some((x) => /source texts differ/.test(x)));
});
