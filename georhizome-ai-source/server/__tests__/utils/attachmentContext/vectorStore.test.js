const fs = require("fs");
const os = require("os");
const path = require("path");

const mockEmbedChunks = jest.fn();
const mockEmbedTextInput = jest.fn();
jest.mock("../../../utils/helpers", () => ({
  getEmbeddingEngineSelection: () => ({
    model: "m",
    dimension: 2,
    embedChunks: mockEmbedChunks,
    embedTextInput: mockEmbedTextInput,
  }),
}));

const vs = require("../../../utils/attachmentContext/vectorStore");

let dir;
let cfg;
beforeEach(() => {
  dir = fs.mkdtempSync(path.join(os.tmpdir(), "sidecar-"));
  cfg = {
    chunk_chars: 500,
    chunk_overlap_chars: 50,
    max_chunks_per_doc: 100,
    embed_timeout_ms: 200,
    sidecar_dir: dir,
  };
  mockEmbedChunks.mockReset();
  mockEmbedTextInput.mockReset();
});
afterEach(() => fs.rmSync(dir, { recursive: true, force: true }));

const chunks = [
  { id: "a#1#0", page: 1, offset: 0, text: "alpha", fileIdx: 0 },
  { id: "a#1#9", page: 1, offset: 9, text: "beta", fileIdx: 0 },
];

test("sidecarPath stays inside sidecar_dir on traversal", () => {
  const p = vs.sidecarPath("../../x.json", cfg);
  expect(p.startsWith(dir + path.sep)).toBe(true);
  expect(path.basename(p)).toBe("x.json.json");
});

test("build stores vectors, no lancedb", async () => {
  mockEmbedChunks.mockResolvedValue([
    [1, 0],
    [0, 1],
  ]);
  const data = await vs.build("f.pdf-1.json", chunks, cfg);
  expect(data.vectors).toHaveLength(2);
  expect(data.model).toBe("m");
  expect(vs.load("f.pdf-1.json", cfg).chunks[0].id).toBe("a#1#0");
  const src = fs.readFileSync(
    require.resolve("../../../utils/attachmentContext/vectorStore"),
    "utf8"
  );
  expect(/lancedb/i.test(src)).toBe(false);
});

test("search returns cosine top n; config hash mismatch rebuilds", async () => {
  mockEmbedChunks.mockResolvedValue([
    [1, 0],
    [0, 1],
  ]);
  mockEmbedTextInput.mockResolvedValue([0, 1]);
  const hits = await vs.search("f.json", "q", 1, { chunks, cfg });
  expect(hits[0].id).toBe("a#1#9");
  expect(mockEmbedChunks).toHaveBeenCalledTimes(1);
  await vs.search("f.json", "q", 1, { chunks, cfg });
  expect(mockEmbedChunks).toHaveBeenCalledTimes(1);
  await vs.search("f.json", "q", 1, {
    chunks,
    cfg: { ...cfg, chunk_chars: 300 },
  });
  expect(mockEmbedChunks).toHaveBeenCalledTimes(2);
});

test("embed failure or timeout -> null", async () => {
  mockEmbedChunks.mockRejectedValue(new Error("down"));
  expect(await vs.build("g.json", chunks, cfg)).toBeNull();
  mockEmbedChunks.mockImplementation(() => new Promise(() => {}));
  expect(await vs.build("g.json", chunks, cfg)).toBeNull();
  expect(
    await vs.vectorSearch(
      { query: "q", files: [{ filename: "g.json" }], chunks, poolSize: 2 },
      cfg
    )
  ).toBeNull();
});

test("remove idempotent; prune only unknown", async () => {
  mockEmbedChunks.mockResolvedValue([
    [1, 0],
    [0, 1],
  ]);
  await vs.build("keep.json", chunks, cfg);
  await vs.build("drop.json", chunks, cfg);
  expect(vs.prune(["keep.json"], cfg)).toBe(1);
  expect(vs.load("keep.json", cfg)).not.toBeNull();
  expect(vs.load("drop.json", cfg)).toBeNull();
  vs.remove("keep.json", cfg);
  expect(() => vs.remove("keep.json", cfg)).not.toThrow();
  expect(vs.load("keep.json", cfg)).toBeNull();
});
