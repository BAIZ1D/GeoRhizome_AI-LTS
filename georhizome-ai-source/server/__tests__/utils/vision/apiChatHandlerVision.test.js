process.env.STORAGE_DIR = process.env.STORAGE_DIR || require("os").tmpdir();
jest.mock("../../../utils/comKey", () => ({
  CommunicationKey: jest.fn(),
}));
const mockParseDocument = jest.fn(async () => ({
  success: true,
  documents: [{ pageContent: "x" }],
}));
jest.mock("../../../utils/collectorApi", () => ({
  CollectorApi: jest.fn().mockImplementation(() => ({
    online: async () => true,
    parseDocument: mockParseDocument,
  })),
}));
const fs = require("fs");
const {
  processDocumentAttachments,
} = require("../../../utils/chats/apiChatHandler");

const att = [
  {
    name: "a.pdf",
    mime: "application/anythingllm-document",
    contentString: Buffer.from("hi").toString("base64"),
  },
];

describe("processDocumentAttachments vision (D11)", () => {
  beforeEach(() => {
    mockParseDocument.mockClear();
    jest.spyOn(fs, "writeFileSync").mockImplementation(() => {});
    jest.spyOn(fs, "mkdirSync").mockImplementation(() => {});
  });
  const fn = () => processDocumentAttachments;
  test("workspace flag false -> disabled", async () => {
    await fn()(att, { imageUnderstanding: false });
    expect(mockParseDocument.mock.calls[0][2]).toEqual({ enabled: false });
  });
  test("workspace flag true -> enabled", async () => {
    await fn()(att, { imageUnderstanding: true });
    expect(mockParseDocument.mock.calls[0][2]).toEqual({ enabled: true });
  });
  test("no workspace -> global default ON", async () => {
    await fn()(att, null);
    expect(mockParseDocument.mock.calls[0][2]).toEqual({ enabled: true });
  });
});
