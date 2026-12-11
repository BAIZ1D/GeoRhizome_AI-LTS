process.env.STORAGE_DIR = process.env.STORAGE_DIR || require("os").tmpdir();
const { CollectorApi } = require("../../../utils/collectorApi");

jest.mock("../../../utils/comKey", () => ({
  CommunicationKey: jest.fn().mockImplementation(() => ({
    sign: () => "sig",
    encrypt: () => "enc",
  })),
}));
jest.mock("../../../utils/EncryptionManager", () => ({
  EncryptionManager: jest.fn().mockImplementation(() => ({ xPayload: "x" })),
}));
jest.mock("../../../models/workspace", () => ({
  Workspace: {
    where: jest.fn(async ({ slug }) =>
      slug.in
        .filter((s) => s !== "unknown")
        .map((s) => ({
          slug: s,
          imageUnderstanding: s === "on" ? true : s === "off" ? false : null,
        }))
    ),
  },
}));

const { resolveVisionForSlugs } = require("../../../utils/vision/status");

let bodies;
beforeEach(() => {
  bodies = [];
  global.fetch = jest.fn(async (url, init) => {
    bodies.push({ url, body: JSON.parse(init.body) });
    return { ok: true, json: async () => ({ success: true, documents: [] }) };
  });
});

describe("collector vision options", () => {
  test("processDocument sends options.vision and metadata.vision", async () => {
    await new CollectorApi().processDocument(
      "a.pdf",
      { k: 1 },
      { enabled: false }
    );
    const { body } = bodies[0];
    expect(body.options.vision).toEqual({ enabled: false });
    expect(body.metadata).toEqual({ k: 1, vision: { enabled: false } });
  });
  test("upload-and-embed style: workspace flag true", async () => {
    await new CollectorApi().processDocument("a.pdf", {}, { enabled: true });
    expect(bodies[0].body.options.vision.enabled).toBe(true);
  });
  test("parseDocument (D11) sends vision and keeps absolutePath", async () => {
    await new CollectorApi().parseDocument(
      "a.pdf",
      { absolutePath: "/x" },
      { enabled: false }
    );
    expect(bodies[0].body.options.vision).toEqual({ enabled: false });
    expect(bodies[0].body.options.absolutePath).toBe("/x");
  });
  test("legacy no-workspace callers default ON (R4)", async () => {
    const c = new CollectorApi();
    await c.parseDocument("a.png");
    await c.processDocument("a.png");
    expect(bodies[0].body.options.vision.enabled).toBe(true);
    expect(bodies[1].body.options.vision.enabled).toBe(true);
  });
});

describe("resolveVisionForSlugs (API multi-slug)", () => {
  test("any-on wins", async () => {
    expect(await resolveVisionForSlugs("off,on")).toBe(true);
  });
  test("all off", async () => {
    expect(await resolveVisionForSlugs("off")).toBe(false);
  });
  test("unknown slug / none -> global default", async () => {
    expect(await resolveVisionForSlugs("unknown")).toBe(true);
    expect(await resolveVisionForSlugs("")).toBe(true);
  });
});
