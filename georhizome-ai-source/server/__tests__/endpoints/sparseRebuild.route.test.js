/* eslint-env jest */
let mockMulti = false;
const mockRoleCalls = [];
const mockProvider = {
  uri: "/tmp/lance",
  sparseStatus: jest.fn(),
  sparseCounts: jest.fn(),
};
jest.mock("../../utils/hybrid/config", () => ({
  loadHybridConfig: () => ({ enabled: true }),
}));
jest.mock("../../utils/sparse/config", () => ({
  loadSparseConfig: () => ({ enabled: true }),
}));
jest.mock("../../utils/sparse/rebuild", () => ({
  getJob: jest.fn(),
  startRebuild: jest.fn(),
}));
let mockProviderObj = mockProvider;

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
  flexUserRoleValid: (roles) => {
    mockRoleCalls.push(roles);
    return (_q, _s, n) => n && n();
  },
  ROLES: { all: "<all>", admin: "admin", manager: "manager" },
}));
jest.mock("../../utils/files", () => ({
  normalizePath: jest.fn(),
  isWithin: jest.fn(),
}));
jest.mock("../../models/documents", () => ({ Document: {} }));
jest.mock("../../models/vectors", () => ({ DocumentVectors: {} }));
jest.mock("../../models/workspaceChats", () => ({ WorkspaceChats: {} }));
jest.mock("../../models/telemetry", () => ({ Telemetry: {} }));
jest.mock("../../models/eventLogs", () => ({ EventLogs: {} }));
jest.mock("../../models/workspacesSuggestedMessages", () => ({
  WorkspaceSuggestedMessages: {},
}));
jest.mock("../../models/workspaceThread", () => ({ WorkspaceThread: {} }));
jest.mock("../../utils/files/multer", () => ({}));
jest.mock("../../utils/files/pfp", () => ({}));
jest.mock("../../utils/files/purgeDocument", () => ({}));
jest.mock("../../utils/collectorApi", () => ({ CollectorApi: class {} }));
jest.mock("../../utils/TextToSpeech", () => ({}));
jest.mock("../../utils/helpers/search", () => ({}));
jest.mock("../../utils/helpers/chat/responses", () => ({}));
jest.mock("../../utils/middleware/validWorkspace", () => ({}));
jest.mock("../../endpoints/utils", () => ({}));
jest.mock("../../endpoints/workspacesParsedFiles", () => ({
  workspaceParsedFilesEndpoints: jest.fn(),
}));

const { Workspace } = require("../../models/workspace");
const rebuild = require("../../utils/sparse/rebuild");
const { KnowledgeSyncError } = require("../../utils/knowledgeSync/errors");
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
  const r = { statusCode: null, body: undefined };
  r.status = (c) => ((r.statusCode = c), r);
  r.json = (b) => ((r.body = b), r);
  r.sendStatus = (c) => ((r.statusCode = c), r);
  r.end = () => r;
  return r;
};
const post = async (slug = "w1") => {
  const [mws, handler] = routes["post /workspace/:slug/sparse-rebuild"];
  const res = mkRes();
  await handler({ params: { slug } }, res);
  return { res, mws };
};

beforeEach(() => {
  mockMulti = false;
  mockProviderObj = mockProvider;
  jest.clearAllMocks();
  jest.spyOn(console, "error").mockImplementation(() => {});
});

describe("sparse-rebuild routes", () => {
  test("POST gated to admin/manager", () => {
    expect(routes["post /workspace/:slug/sparse-rebuild"][0]).toHaveLength(2);
    expect(mockRoleCalls).toContainEqual(["admin", "manager"]);
  });

  test("invisible workspace -> 400, never started", async () => {
    mockMulti = true;
    Workspace.getWithUser.mockResolvedValue(null);
    const { res } = await post("secret");
    expect(res.statusCode).toBe(400);
    expect(rebuild.startRebuild).not.toHaveBeenCalled();
  });

  test("start -> 200 job; repeat returns same job id; uses DB slug", async () => {
    Workspace.get.mockResolvedValue({ slug: "db-slug" });
    const job = {
      id: "j1",
      state: "running",
      current: 1,
      total: 5,
      secret: "x",
    };
    rebuild.startRebuild.mockReturnValue(job);
    const a = await post("raw-slug");
    const b = await post("raw-slug");
    expect(a.res.statusCode).toBe(200);
    expect(a.res.body.job.id).toBe("j1");
    expect(b.res.body.job.id).toBe("j1");
    expect(a.res.body.job.secret).toBeUndefined();
    expect(rebuild.startRebuild).toHaveBeenCalledWith("db-slug", {
      uri: "/tmp/lance",
    });
  });

  test("KS_E_BUSY -> 409", async () => {
    Workspace.get.mockResolvedValue({ slug: "w1" });
    rebuild.startRebuild.mockImplementation(() => {
      throw new KnowledgeSyncError("KS_E_BUSY");
    });
    const { res } = await post();
    expect(res.statusCode).toBe(409);
    expect(res.body).toEqual({ error: "KS_E_BUSY" });
  });

  test("other error -> 500 without body", async () => {
    Workspace.get.mockResolvedValue({ slug: "w1" });
    rebuild.startRebuild.mockImplementation(() => {
      throw new Error("boom");
    });
    const { res } = await post();
    expect(res.statusCode).toBe(500);
    expect(res.body).toBeUndefined();
  });

  test("provider without uri -> 400 UNSUPPORTED_VECTOR_DB", async () => {
    mockProviderObj = {};
    Workspace.get.mockResolvedValue({ slug: "w1" });
    const { res } = await post();
    expect(res.statusCode).toBe(400);
    expect(res.body).toEqual({ error: "UNSUPPORTED_VECTOR_DB" });
    expect(rebuild.startRebuild).not.toHaveBeenCalled();
  });

  test("GET returns job scoped to DB slug", async () => {
    Workspace.get.mockResolvedValue({ slug: "db-slug" });
    rebuild.getJob.mockReturnValue({ id: "j2", state: "completed" });
    const [mws, handler] = routes["get /workspace/:slug/sparse-rebuild"];
    const res = mkRes();
    await handler({ params: { slug: "raw" } }, res);
    expect(mws).toHaveLength(2);
    expect(res.body.job.state).toBe("completed");
    expect(rebuild.getJob).toHaveBeenCalledWith("db-slug", {
      uri: "/tmp/lance",
    });
  });
});
