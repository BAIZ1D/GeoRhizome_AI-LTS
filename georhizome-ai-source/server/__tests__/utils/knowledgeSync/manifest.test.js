const {
  buildManifest,
  validateManifest,
  newRandomId,
  releaseTag,
} = require("../../../utils/knowledgeSync/manifest");

const valid = () => ({
  formatVersion: 1,
  workspace: { name: "ワーク", slug: "my-ws", randomId: "7f3a9c2e" },
  versionId: 3,
  embedder: {
    modelId: "m",
    dimension: 768,
    normalization: true,
    prefixes: { query: "q: ", document: "d: " },
  },
  chunking: { chunkSize: 1024, overlap: 20 },
  rowCount: 10,
  vectorIdHash: "a".repeat(64),
  files: [{ path: "lancedb/x.lance", size: 5, sha256: "b".repeat(64) }],
  versions: { lancedb: "1", app: "1" },
  createdAt: "2026-01-01T00:00:00.000Z",
});
const sparse = (o = {}) => ({
  buildState: "ready",
  modelId: "splade",
  revision: "abc123",
  vocabSize: 32000,
  rowsWithSparse: 5,
  digest: "c".repeat(64),
  ...o,
});
const v2 = (o) => ({ ...valid(), formatVersion: 2, sparse: sparse(o) });
const code = (fn) => {
  try {
    fn();
  } catch (e) {
    return e.code;
  }
};

test("valid manifest frozen", () => {
  expect(Object.isFrozen(validateManifest(valid()))).toBe(true);
  expect(Object.isFrozen(buildManifest(valid()))).toBe(true);
});
test.each([
  ["missing rowCount", (m) => delete m.rowCount],
  ["extra key", (m) => (m.foo = 1)],
  ["formatVersion 2 without sparse", (m) => (m.formatVersion = 2)],
  ["formatVersion 3", (m) => (m.formatVersion = 3)],
  ["sparse on v1", (m) => (m.sparse = sparse())],
  ["bad sha", (m) => (m.files[0].sha256 = "zz")],
  ["bad versionId", (m) => (m.versionId = 0)],
  ["traversal path", (m) => (m.files[0].path = "../x")],
  ["nested extra", (m) => (m.chunking.x = 1)],
])("rejects %s", (_n, mut) => {
  const m = valid();
  mut(m);
  expect(code(() => validateManifest(m))).toBe("KS_E_MANIFEST");
});
test("random id and tag", () => {
  expect(newRandomId()).toMatch(/^[0-9a-f]{8}$/);
  expect(releaseTag("7f3a9c2e", 4)).toBe("ks-7f3a9c2e-v4");
  expect(code(() => releaseTag("ワーク", 1))).toBe("KS_E_MANIFEST");
});

describe("manifest v2 sparse", () => {
  test("valid ready, mixed, unknown", () => {
    expect(validateManifest(v2()).formatVersion).toBe(2);
    expect(
      validateManifest(
        v2({
          buildState: "mixed",
          modelId: null,
          revision: null,
          vocabSize: null,
        })
      ).sparse.buildState
    ).toBe("mixed");
    expect(
      validateManifest(
        v2({
          buildState: "unknown",
          modelId: null,
          revision: null,
          vocabSize: null,
        })
      ).formatVersion
    ).toBe(2);
  });
  test.each([
    ["extra sparse key", { extra: 1 }],
    ["bad digest", { digest: "ZZ" }],
    ["ready null modelId", { modelId: null }],
    ["ready null vocab", { vocabSize: null }],
    ["vocab over cap", { vocabSize: 65537 }],
    ["rowsWithSparse > rowCount", { rowsWithSparse: 11 }],
    ["bad state", { buildState: "nope" }],
  ])("rejects %s", (_n, o) => {
    expect(code(() => validateManifest(v2(o)))).toBe("KS_E_MANIFEST");
  });
  test("buildManifest without sparse is v1 with no sparse key", () => {
    const m = buildManifest(valid());
    expect(m.formatVersion).toBe(1);
    expect(Object.keys(m)).not.toContain("sparse");
  });
  test("buildManifest with sparse is v2", () => {
    const m = buildManifest({ ...valid(), sparse: sparse() });
    expect(m.formatVersion).toBe(2);
    expect(m.sparse.digest).toBe("c".repeat(64));
  });
});
