const mockStore = new Map();
const mockPrisma = {
  system_settings: {
    findFirst: jest.fn(async ({ where }) =>
      mockStore.has(where.label) ? { value: mockStore.get(where.label) } : null
    ),
    upsert: jest.fn(async ({ where, create }) => {
      mockStore.set(where.label, create.value);
    }),
    deleteMany: jest.fn(async ({ where }) => {
      mockStore.delete(where.label);
    }),
  },
};
jest.mock("../../../utils/prisma", () => mockPrisma);

const sb = require("../../../utils/knowledgeSync/sparseBuild");

const META = { modelId: "m-a", revision: "r1", vocabSize: 100 };
const READY = { ...META, state: "ready" };

beforeEach(() => mockStore.clear());

describe("label", () => {
  test("never uses the ks_job_ prefix", () => {
    expect(sb.buildLabel("ws1")).toBe("ks_sparse_build_ws1");
    expect(sb.buildLabel("ks_job_x").startsWith("ks_job_")).toBe(false);
  });
});

describe("read/write/delete", () => {
  test("round trip", async () => {
    expect(await sb.readBuild("ws1")).toBeNull();
    await sb.writeBuild(mockPrisma, "ws1", READY);
    const r = await sb.readBuild("ws1");
    expect(r).toMatchObject(READY);
    expect(typeof r.updatedAt).toBe("string");
    await sb.deleteBuild(mockPrisma, "ws1");
    expect(await sb.readBuild("ws1")).toBeNull();
    await expect(sb.deleteBuild(mockPrisma, "ws1")).resolves.toBeUndefined();
  });

  test("malformed JSON -> null", async () => {
    mockStore.set(sb.buildLabel("ws1"), "{not json");
    expect(await sb.readBuild("ws1")).toBeNull();
  });

  test("malformed fields never read as ready", async () => {
    mockStore.set(
      sb.buildLabel("ws1"),
      JSON.stringify({ state: "ready", modelId: 5, vocabSize: "x" })
    );
    expect((await sb.readBuild("ws1")).state).toBe("unknown");
    mockStore.set(sb.buildLabel("ws1"), JSON.stringify({ state: "bogus" }));
    expect((await sb.readBuild("ws1")).state).toBe("unknown");
  });
});

describe("mergeEncodeMeta", () => {
  test("no sparse before -> ready from meta", () => {
    expect(sb.mergeEncodeMeta(null, META, { hadSparseBefore: false })).toEqual(
      READY
    );
  });
  test("no sparse before + no meta -> unknown", () => {
    expect(
      sb.mergeEncodeMeta(null, null, { hadSparseBefore: false }).state
    ).toBe("unknown");
  });
  test("legacy sparse, no record -> unknown, no backfill", () => {
    expect(sb.mergeEncodeMeta(null, META, { hadSparseBefore: true })).toEqual({
      modelId: null,
      revision: null,
      vocabSize: null,
      state: "unknown",
    });
  });
  test("prior unknown stays unknown", () => {
    const prior = { modelId: null, revision: null, vocabSize: null, state: "unknown" };
    expect(sb.mergeEncodeMeta(prior, META, { hadSparseBefore: true }).state).toBe(
      "unknown"
    );
  });
  test("prior mixed stays mixed", () => {
    expect(
      sb.mergeEncodeMeta({ ...READY, state: "mixed" }, META, {
        hadSparseBefore: true,
      }).state
    ).toBe("mixed");
  });
  test("prior ready + identical -> ready", () => {
    expect(sb.mergeEncodeMeta(READY, META, { hadSparseBefore: true })).toEqual(
      READY
    );
  });
  test.each([
    ["modelId", { modelId: "m-b" }],
    ["revision", { revision: "r2" }],
    ["vocabSize", { vocabSize: 200 }],
    ["revision null", { revision: null }],
  ])("prior ready + different %s -> mixed", (_n, diff) => {
    const r = sb.mergeEncodeMeta(READY, { ...META, ...diff }, {
      hadSparseBefore: true,
    });
    expect(r.state).toBe("mixed");
  });
  test("prior ready + missing meta -> mixed", () => {
    expect(sb.mergeEncodeMeta(READY, null, { hadSparseBefore: true }).state).toBe(
      "mixed"
    );
  });
});

describe("mergeMetaSequence", () => {
  test("empty -> null, not mixed", () => {
    expect(sb.mergeMetaSequence([])).toEqual({ meta: null, mixed: false });
  });
  test("consistent -> single meta", () => {
    expect(sb.mergeMetaSequence([META, { ...META }])).toEqual({
      meta: META,
      mixed: false,
    });
  });
  test("inconsistent -> mixed", () => {
    expect(
      sb.mergeMetaSequence([META, { ...META, revision: "r2" }]).mixed
    ).toBe(true);
  });
  test("invalid first meta -> mixed, null meta", () => {
    expect(sb.mergeMetaSequence([{}])).toEqual({ meta: null, mixed: true });
  });
});

describe("effectiveSparseBuild", () => {
  test("returns null fields when config has none (no invented fallback)", () => {
    jest.resetModules();
    jest.doMock("../../../utils/sparse/config", () => ({
      loadSparseConfig: () => ({ modelName: null, revision: null }),
    }));
    const fresh = require("../../../utils/knowledgeSync/sparseBuild");
    expect(fresh.effectiveSparseBuild()).toEqual({
      modelId: null,
      revision: null,
    });
    jest.dontMock("../../../utils/sparse/config");
  });
});
