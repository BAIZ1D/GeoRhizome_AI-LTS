// Frozen v1.1 validators (copied verbatim from tag v1.1) prove KS-03:
// a v1.1 client fails closed on v2 manifests and v2 indexes.
const frozenManifest = require("./manifest");
const frozenIndex = require("./publicIndex");
const {
  buildManifest,
  validateManifest,
} = require("../../../../utils/knowledgeSync/manifest");
const {
  buildPublicIndex,
} = require("../../../../utils/knowledgeSync/publicIndex");

const base = () => ({
  workspace: { name: "WS", slug: "ws", randomId: "7f3a9c2e" },
  versionId: 2,
  embedder: {
    modelId: "m",
    dimension: 768,
    normalization: true,
    prefixes: { query: "", document: "" },
  },
  chunking: { chunkSize: 1024, overlap: 0 },
  rowCount: 25,
  vectorIdHash: "a".repeat(64),
  files: [{ path: "lancedb/x.lance", size: 1, sha256: "b".repeat(64) }],
  versions: { lancedb: "1", app: "1" },
  createdAt: "2026-01-01T00:00:00.000Z",
});
const sparse = {
  buildState: "ready",
  modelId: "splade",
  revision: "r1",
  vocabSize: 32000,
  rowsWithSparse: 25,
  digest: "c".repeat(64),
};
const parts = [{ size: 3, sha256: "d".repeat(64) }];
const codeOf = (fn) => {
  try {
    fn();
  } catch (e) {
    return e.code;
  }
  return null;
};

test("frozen v1.1 manifest validator refuses a v2 manifest", () => {
  const v2 = buildManifest({ ...base(), sparse });
  expect(v2.formatVersion).toBe(2);
  expect(codeOf(() => frozenManifest.validateManifest({ ...v2 }))).toBe(
    "KS_E_MANIFEST"
  );
});

test("frozen v1.1 index validator refuses a v2 index", () => {
  const v2 = buildManifest({ ...base(), sparse });
  const idx = buildPublicIndex(v2, parts);
  expect(idx.formatVersion).toBe(2);
  expect(codeOf(() => frozenIndex.validatePublicIndex({ ...idx }))).toBe(
    "KS_E_MANIFEST"
  );
});

test("v1 manifest and index pass both frozen and current validators", () => {
  const v1 = buildManifest(base());
  expect(v1.formatVersion).toBe(1);
  expect(frozenManifest.validateManifest({ ...v1 }).formatVersion).toBe(1);
  expect(validateManifest({ ...v1 }).formatVersion).toBe(1);
  const idx = buildPublicIndex(v1, parts);
  expect(frozenIndex.validatePublicIndex({ ...idx }).formatVersion).toBe(1);
});
