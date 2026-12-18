const mockFindMany = jest.fn();
const mockDeleteMany = jest.fn();
jest.mock("../../utils/prisma", () => ({
  workspace_parsed_files: {
    findMany: (...a) => mockFindMany(...a),
    deleteMany: (...a) => mockDeleteMany(...a),
  },
}));
jest.mock("../../models/eventLogs", () => ({ EventLogs: {} }));
jest.mock("../../models/documents", () => ({ Document: {} }));
jest.mock("../../utils/files", () => ({
  documentsPath: "/tmp/x",
  directUploadsPath: "/tmp/y",
}));
jest.mock("../../utils/attachmentContext/vectorStore", () => ({
  remove: jest.fn(),
}));

const vectorStore = require("../../utils/attachmentContext/vectorStore");
const { WorkspaceParsedFiles } = require("../../models/workspaceParsedFiles");

test("delete unlinks sidecars before deleteMany and keeps return contract", async () => {
  const order = [];
  vectorStore.remove.mockImplementation((f) => order.push(`rm:${f}`));
  mockFindMany.mockResolvedValue([
    { filename: "a.json" },
    { filename: "b.json" },
  ]);
  mockDeleteMany.mockImplementation(async () => {
    order.push("deleteMany");
    return { count: 2 };
  });
  expect(await WorkspaceParsedFiles.delete({ threadId: 1 })).toBe(true);
  expect(order).toEqual(["rm:a.json", "rm:b.json", "deleteMany"]);
});

test("sidecar lookup failure never blocks row deletion", async () => {
  mockFindMany.mockRejectedValue(new Error("db"));
  mockDeleteMany.mockResolvedValue({ count: 0 });
  expect(await WorkspaceParsedFiles.delete({ id: 9 })).toBe(false);
  expect(mockDeleteMany).toHaveBeenCalled();
});
