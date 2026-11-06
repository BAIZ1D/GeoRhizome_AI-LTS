/* eslint-env jest */
jest.mock("../../../models/eventLogs", () => ({ EventLogs: {} }));
jest.mock("../../../utils/knowledgeSync/locks", () => ({}));
const stageStore = require("../../../utils/sparse/stageStore");
const { emitProgress } = require("../../../utils/EmbeddingWorkerManager");

let t = 1000;
beforeEach(() => {
  t = 1000;
  stageStore._resetForTests(() => t);
});

describe("stageStore", () => {
  test("bind seeds dense and resolves by original name", () => {
    stageStore.bind("ws", "a.pdf", "custom-documents/a.json");
    expect(stageStore.getForUpload("ws", "a.pdf")).toEqual({
      stage: "dense",
      current: 0,
      total: 0,
    });
    expect(stageStore.getForUpload("other", "a.pdf")).toBeNull();
  });

  test("sparse, complete, fail", () => {
    stageStore.bind("ws", "a.pdf", "loc");
    stageStore.setStage("ws", "loc", { stage: "sparse", current: 2, total: 5 });
    expect(stageStore.getForUpload("ws", "a.pdf").stage).toBe("sparse");
    stageStore.complete("ws", "a.pdf");
    expect(stageStore.getForUpload("ws", "a.pdf").stage).toBe("complete");
    stageStore.fail("ws", "a.pdf", "SPARSE_E_DEGRADED");
    expect(stageStore.getForUpload("ws", "a.pdf")).toMatchObject({
      stage: "failed",
      code: "SPARSE_E_DEGRADED",
    });
  });

  test("TTL expiry", () => {
    stageStore.bind("ws", "a.pdf", "loc");
    t += stageStore.TTL_MS + 1;
    expect(stageStore.getForUpload("ws", "a.pdf")).toBeNull();
  });

  test("emitProgress chunk_progress feeds dense; other events ignored", () => {
    stageStore.bind("ws", "a.pdf", "loc");
    emitProgress("ws", {
      type: "chunk_progress",
      workspaceSlug: "ws",
      filename: "loc",
      chunksProcessed: 3,
      totalChunks: 9,
    });
    expect(stageStore.getForUpload("ws", "a.pdf")).toEqual({
      stage: "dense",
      current: 3,
      total: 9,
    });
    emitProgress("ws", {
      type: "doc_complete",
      workspaceSlug: "ws",
      filename: "loc",
    });
    expect(stageStore.getForUpload("ws", "a.pdf").current).toBe(3);
  });
});
