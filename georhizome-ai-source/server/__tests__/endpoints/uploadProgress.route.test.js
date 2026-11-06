/* eslint-env jest */
let mockMulti = false;
let mockHybridEnabled = true;
let mockSparseEnabled = true;
const mockProvider = { sparseStatus: jest.fn(), sparseCounts: jest.fn() };
jest.mock("../../utils/hybrid/config", () => ({
  loadHybridConfig: () => ({ enabled: mockHybridEnabled }),
}));
jest.mock("../../utils/sparse/config", () => ({
  loadSparseConfig: () => ({ enabled: mockSparseEnabled }),
}));
jest.mock("../../utils/sparse/rebuild", () => ({
  getJob: jest.fn(() => ({ state: "idle" })),
  startRebuild: jest.fn(),
}));
let mockProviderObj = mockProvider;
const mockCollector = {
  online: jest.fn(),
  processDocument: jest.fn(),
  getUploadProgress: jest.fn(),
  log: jest.fn(),
};

jest.mock("../../utils/http", () => ({
  reqBody: jest.fn(),
  multiUserMode: jest.fn(() => mockMulti),
  userFromSession: jest.fn(async () => ({ id: 3, role: "default" })),
  safeJsonParse: jest.fn(),
}));
jest.mock("../../models/workspace", () => ({
  Workspace: {
    get: jest.fn(),
    getWithUser: jest.fn(),
    where: jest.fn(),
    whereWithUser: jest.fn(),
  },
}));
jest.mock("../../utils/helpers", () => ({
  getVectorDbClass: () => mockProviderObj,
}));
jest.mock("../../utils/middleware/validatedRequest", () => ({
  validatedRequest: (_q, _s, n) => n && n(),
}));
jest.mock("../../utils/middleware/multiUserProtected", () => ({
  flexUserRoleValid: () => (_q, _s, n) => n && n(),
  ROLES: { all: "<all>" },
}));
jest.mock("../../utils/files", () => ({
  normalizePath: jest.fn(),
  isWithin: jest.fn(),
}));
jest.mock("../../models/documents", () => ({
  Document: { addDocuments: jest.fn() },
}));
jest.mock("../../models/vectors", () => ({ DocumentVectors: {} }));
jest.mock("../../models/workspaceChats", () => ({ WorkspaceChats: {} }));
jest.mock("../../models/telemetry", () => ({
  Telemetry: { sendTelemetry: jest.fn() },
}));
jest.mock("../../models/eventLogs", () => ({
  EventLogs: { logEvent: jest.fn() },
}));
jest.mock("../../models/workspacesSuggestedMessages", () => ({
  WorkspaceSuggestedMessages: {},
}));
jest.mock("../../models/workspaceThread", () => ({ WorkspaceThread: {} }));
jest.mock("../../utils/files/multer", () => ({
  handleFileUpload: (_q, _s, n) => n && n(),
}));
jest.mock("../../utils/files/pfp", () => ({}));
jest.mock("../../utils/files/purgeDocument", () => ({}));
jest.mock("../../utils/collectorApi", () => ({
  CollectorApi: class {
    constructor() {
      return mockCollector;
    }
  },
}));
jest.mock("../../utils/TextToSpeech", () => ({}));
jest.mock("../../utils/helpers/search", () => ({}));
jest.mock("../../utils/helpers/chat/responses", () => ({}));
jest.mock("../../utils/middleware/validWorkspace", () => ({}));
jest.mock("../../endpoints/utils", () => ({}));
jest.mock("../../endpoints/workspacesParsedFiles", () => ({
  workspaceParsedFilesEndpoints: jest.fn(),
}));

const { Workspace } = require("../../models/workspace");
const { Document } = require("../../models/documents");
const stageStore = require("../../utils/sparse/stageStore");
const { workspaceEndpoints } = require("../../endpoints/workspaces");

const routes = {};
const app = new Proxy(
  {},
  {
    get:
      (_t, method) =>
      (path, ...rest) => {
        routes[`${method} ${path}`] = rest;
      },
  }
);
workspaceEndpoints(app);

const mkRes = () => {
  const r = { statusCode: null, body: undefined, locals: {} };
  r.status = (c) => ((r.statusCode = c), r);
  r.json = (b) => ((r.body = b), r);
  r.sendStatus = (c) => ((r.statusCode = c), r);
  r.end = () => r;
  return r;
};
const poll = async (slug, filename) => {
  const [, handler] = routes["get /workspace/:slug/upload-progress"];
  const res = mkRes();
  await handler({ params: { slug }, query: { filename } }, res);
  return res.body;
};
const upload = async (slug, name) => {
  const [, handler] = routes["post /workspace/:slug/upload-and-embed"];
  const res = mkRes();
  await handler({ params: { slug }, file: { originalname: name } }, res);
  return res;
};

beforeEach(() => {
  stageStore._resetForTests();
  jest.spyOn(console, "error").mockImplementation(() => {});
  Workspace.get.mockResolvedValue({ id: 1, slug: "ws" });
  mockCollector.online.mockResolvedValue(true);
  mockCollector.processDocument.mockResolvedValue({
    success: true,
    documents: [{ id: "d1", location: "custom-documents/a.json" }],
  });
  mockCollector.getUploadProgress.mockResolvedValue({ current: 1, total: 4 });
});

describe("upload-progress", () => {
  test("no stage -> collector data with convert", async () => {
    expect(await poll("ws", "a.pdf")).toEqual({
      current: 1,
      total: 4,
      stage: "convert",
    });
  });
  test("collector failure keeps waiting shape", async () => {
    mockCollector.getUploadProgress.mockRejectedValue(new Error("x"));
    expect(await poll("ws", "a.pdf")).toEqual({
      message: "Waiting for processor...",
      stage: "convert",
    });
  });
  test("bound stage returned, not leaked across slugs", async () => {
    stageStore.bind("ws", "a.pdf", "loc");
    stageStore.setStage("ws", "loc", { stage: "sparse", current: 2, total: 6 });
    expect(await poll("ws", "a.pdf")).toEqual({
      stage: "sparse",
      current: 2,
      total: 6,
    });
    expect((await poll("other", "a.pdf")).stage).toBe("convert");
  });
});

describe("upload-and-embed", () => {
  test("success binds and completes", async () => {
    Document.addDocuments.mockResolvedValue({ failedToEmbed: [], errors: [] });
    const res = await upload("ws", "a.pdf");
    expect(res.body.success).toBe(true);
    expect(stageStore.getForUpload("ws", "a.pdf").stage).toBe("complete");
  });
  test("sparse failure returns code only and marks failed", async () => {
    Document.addDocuments.mockResolvedValue({
      failedToEmbed: ["a"],
      errors: ["raw secret text"],
      errorCodes: ["SPARSE_E_DEGRADED"],
    });
    const res = await upload("ws", "a.pdf");
    expect(res.body).toEqual({
      success: false,
      error: "SPARSE_E_DEGRADED",
      document: null,
    });
    expect(stageStore.getForUpload("ws", "a.pdf")).toMatchObject({
      stage: "failed",
      code: "SPARSE_E_DEGRADED",
    });
  });
  test("thrown embed marks failed with generic code", async () => {
    Document.addDocuments.mockRejectedValue(new Error("boom /path"));
    const res = await upload("ws", "a.pdf");
    expect(res.statusCode).toBe(500);
    expect(res.body.error).toBe("UPLOAD_E_EMBED");
    expect(stageStore.getForUpload("ws", "a.pdf").stage).toBe("failed");
  });
  test("processing failure hides reason", async () => {
    mockCollector.processDocument.mockResolvedValue({
      success: false,
      reason: "/etc/secret",
    });
    const res = await upload("ws", "a.pdf");
    expect(res.body.error).toBe("UPLOAD_E_PROCESSING");
  });
  test("collector offline", async () => {
    mockCollector.online.mockResolvedValue(false);
    expect((await upload("ws", "a.pdf")).body.error).toBe(
      "UPLOAD_E_PROCESSING"
    );
  });
});
