/* eslint-env jest */
const G = (global.__evc = { hybridCfg: null, rerankCfg: null });

jest.mock("../../../utils/files", () => ({
  storeVectorResult: jest.fn(async () => {}),
  cachedVectorInformation: jest.fn(async () => ({ exists: false, chunks: [] })),
}));
jest.mock("../../../models/systemSettings", () => ({
  SystemSettings: { getValueOrFallback: jest.fn(async () => 0) },
}));
jest.mock("../../../models/vectors", () => ({
  DocumentVectors: {
    bulkInsert: jest.fn(async () => {}),
    delete: jest.fn(async () => true),
    where: jest.fn(async () => []),
  },
}));
jest.mock("../../../utils/knowledgeSync/marker", () => ({
  isSynced: jest.fn(async () => false),
}));
jest.mock("../../../utils/sparse/status", () => ({
  sparseStatus: jest.fn(async () => "ready"),
  sparseCounts: jest.fn(async () => ({})),
}));
jest.mock("../../../utils/hybrid/config", () => ({
  loadHybridConfig: jest.fn(() => global.__evc.hybridCfg),
}));
jest.mock("../../../utils/hybrid/queryEncoder", () => ({
  encodeQuery: jest.fn(),
}));
jest.mock("../../../utils/hybrid/sparseScan", () => ({
  scoreTable: jest.fn(),
}));
jest.mock("../../../utils/rerankerClient", () => {
  const actual = jest.requireActual("../../../utils/rerankerClient");
  return {
    ...actual,
    loadRerankerConfig: jest.fn(() => global.__evc.rerankCfg),
    rerank: jest.fn(),
  };
});

const rerankerClient = require("../../../utils/rerankerClient");
const { encodeQuery } = require("../../../utils/hybrid/queryEncoder");
const { scoreTable } = require("../../../utils/hybrid/sparseScan");
const { loadHybridConfig } = require("../../../utils/hybrid/config");
const {
  LanceDb: LanceDbClass,
} = require("../../../utils/vectorDbProviders/lance");
const LanceDb = new LanceDbClass();

const N = 12;
const UUID = (i) => `00000000-0000-4000-8000-${String(i).padStart(12, "0")}`;
const rows = Array.from({ length: N }, (_, i) => ({
  id: UUID(i),
  text: `t${i}`,
  title: `d${i}`,
  published: "p",
  vector: [0],
  _distance: i / 100,
}));
const table = {
  vectorSearch: () => {
    const q = {
      distanceType: () => q,
      limit: (n) => {
        q.n = n;
        return q;
      },
      toArray: async () => rows.slice(0, q.n),
    };
    return q;
  },
  schema: async () => ({ fields: [{ name: "id" }, { name: "text" }] }),
  query: () => {
    const q = {
      where: () => q,
      select: () => q,
      limit: () => q,
      toArray: async () => [],
    };
    return q;
  },
};
const client = { openTable: async () => table };
const base = { client, namespace: "ns", query: "q", queryVector: [0], topN: 3 };

beforeEach(() => {
  G.hybridCfg = {
    enabled: true,
    rrf_k: 60,
    dense_top_n: 10,
    sparse_top_n: 10,
    leg_timeout_ms: 400,
    sparse_query_timeout_ms: 400,
  };
  G.rerankCfg = {
    enabled: true,
    wide_candidate_count: 4,
    final_top_k: 2,
    min_reranker_score: -100,
  };
  loadHybridConfig.mockClear();
  rerankerClient.loadRerankerConfig.mockClear();
  encodeQuery.mockReset();
  encodeQuery.mockResolvedValue({
    vec: { indices: [1], values: [1] },
    reason: null,
  });
  scoreTable.mockReset();
  scoreTable.mockImplementation(async () =>
    rows
      .slice()
      .reverse()
      .slice(0, 10)
      .map((r, i) => ({ id: r.id, score: 10 - i }))
  );
  rerankerClient.rerank.mockReset();
  rerankerClient.rerank.mockImplementation(async ({ candidates }) => ({
    results: candidates.map((c, i) => ({ id: c.id, score: 10 - i })),
    reason: null,
  }));
});

describe("evalOpts opt-in capture", () => {
  test("(a) no evalOpts: same result as null evalOpts, no capture side effects", async () => {
    const a = await LanceDb.rerankedSimilarityResponse({ ...base });
    const b = await LanceDb.rerankedSimilarityResponse({
      ...base,
      evalOpts: null,
    });
    expect(a).toEqual(b);
    expect(a.contextTexts).toHaveLength(2);
    const h1 = await LanceDb.hybridSimilarityResponse({ ...base });
    const h2 = await LanceDb.hybridSimilarityResponse({
      ...base,
      evalOpts: null,
    });
    expect(h1).toEqual(h2);
    expect(h1.result.contextTexts).toHaveLength(2);
    expect(h1.retrievalPath).toBe("hybrid_rerank");
  });

  test("(b) dense capture lengths and pool truncation", async () => {
    const capture = {};
    const res = await LanceDb.rerankedSimilarityResponse({
      ...base,
      evalOpts: { capture, metricDepth: 10 },
    });
    expect(capture.denseIds).toHaveLength(10);
    expect(capture.poolSize).toBe(4);
    expect(capture.rerankedAll).toHaveLength(4);
    expect(res.contextTexts).toHaveLength(2);
    const sent = rerankerClient.rerank.mock.calls[0][0];
    expect(sent.candidates).toHaveLength(4);
    expect(sent.documents).toBeUndefined();
  });

  test("(b) hybrid capture lengths", async () => {
    const capture = {};
    const out = await LanceDb.hybridSimilarityResponse({
      ...base,
      evalOpts: { capture, metricDepth: 10 },
    });
    expect(capture.denseIds).toHaveLength(10);
    expect(capture.sparseIds).toHaveLength(10);
    expect(capture.fusedAll.length).toBeGreaterThan(4);
    expect(capture.poolSize).toBe(4);
    expect(capture.rerankedAll.length).toBeGreaterThan(0);
    expect(capture.rerankedAll.length).toBeLessThanOrEqual(4);
    expect(out.result.contextTexts).toHaveLength(2);
    expect(capture.path).toBe("hybrid_rerank");
  });

  test("(c) skipRerank makes zero reranker calls", async () => {
    await LanceDb.rerankedSimilarityResponse({
      ...base,
      evalOpts: { capture: {}, skipRerank: true, metricDepth: 10 },
    });
    await LanceDb.hybridSimilarityResponse({
      ...base,
      evalOpts: { capture: {}, skipRerank: true, metricDepth: 10 },
    });
    expect(rerankerClient.rerank).not.toHaveBeenCalled();
  });

  test("(d) cfg overrides bypass config loaders", async () => {
    const capture = {};
    await LanceDb.hybridSimilarityResponse({
      ...base,
      evalOpts: {
        capture,
        skipRerank: true,
        rerankerCfg: { ...G.rerankCfg, wide_candidate_count: 6 },
        hybridCfg: { ...G.hybridCfg },
      },
    });
    expect(capture.poolSize).toBe(6);
    expect(loadHybridConfig).not.toHaveBeenCalled();
    expect(rerankerClient.loadRerankerConfig).not.toHaveBeenCalled();
  });

  test("(e) sparseQuery bypasses encodeQuery", async () => {
    await LanceDb.hybridSimilarityResponse({
      ...base,
      evalOpts: {
        capture: {},
        skipRerank: true,
        sparseQuery: { indices: [2], values: [1] },
      },
    });
    expect(encodeQuery).not.toHaveBeenCalled();
    expect(scoreTable.mock.calls[0][1]).toEqual({ indices: [2], values: [1] });
  });
});
