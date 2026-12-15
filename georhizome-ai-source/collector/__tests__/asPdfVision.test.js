const fs = require("fs");

jest.mock("child_process", () => ({ execFile: jest.fn() }));
jest.mock("../utils/files", () => ({
  createdDate: () => "2026-01-01",
  trashFile: jest.fn(),
  writeToServerDocuments: jest.fn(() => ({ location: "x.json" })),
}));
jest.mock("../utils/tokenizer", () => ({ tokenizeString: () => 1 }));
jest.mock("../utils/resolvePython", () => ({
  resolvePythonExecutable: () => "/venv/bin/python3",
}));
jest.mock("../processSingleFile/convert/asPDF/PDFLoader", () =>
  jest.fn().mockImplementation(() => ({ load: async () => [] }))
);
jest.mock("../utils/OCRLoader", () =>
  jest.fn().mockImplementation(() => ({ ocrPDF: async () => [] }))
);

const { execFile } = require("child_process");
const asPdf = require("../processSingleFile/convert/asPDF");
const { resolveVisionTimeoutMs, buildPipelineArgs } = asPdf;

const okExec = (stdout = "# md\n本文") =>
  execFile.mockImplementation((cmd, args, opts, cb) =>
    cb(null, { stdout, stderr: "" })
  );

describe("asPdf pipeline invocation", () => {
  beforeEach(() => {
    execFile.mockReset();
    jest.spyOn(fs, "writeFileSync").mockImplementation(() => {});
  });
  afterEach(() => jest.restoreAllMocks());

  it("passes argv with --vision on and an overall timeout", async () => {
    okExec();
    const file = `/tmp/we"ird; rm -rf x $(id).pdf`;
    await asPdf({
      fullFilePath: file,
      filename: "a.pdf",
      options: { vision: { enabled: true }, absolutePath: true },
    });
    const [cmd, args, opts] = execFile.mock.calls[0];
    expect(cmd).toBe("/venv/bin/python3");
    expect(args.slice(2)).toEqual(["--vision", "on"]);
    expect(args[1]).toBe(file); // untouched argv entry: no shell, no quoting
    expect(opts.maxBuffer).toBe(200 * 1024 * 1024);
    expect(opts.timeout).toBeGreaterThan(0);
  });

  it("passes --vision off and no timeout when the flag is absent or false", async () => {
    for (const options of [{}, { vision: { enabled: false } }, { vision: {} }]) {
      execFile.mockReset();
      okExec();
      await asPdf({
        fullFilePath: "/tmp/a.pdf",
        filename: "a.pdf",
        options: { ...options, absolutePath: true },
      });
      const [, args, opts] = execFile.mock.calls[0];
      expect(args.slice(2)).toEqual(["--vision", "off"]);
      expect(opts.timeout).toBeUndefined();
    }
  });

  it("persists the run's vision flag in the stored document (D10)", async () => {
    const { writeToServerDocuments } = require("../utils/files");
    for (const [options, expected] of [
      [{ vision: { enabled: true } }, true],
      [{ vision: { enabled: false } }, false],
      [{}, false],
    ]) {
      writeToServerDocuments.mockClear();
      okExec();
      await asPdf({
        fullFilePath: "/tmp/a.pdf",
        filename: "a.pdf",
        options: { ...options, absolutePath: true },
      });
      const { data } = writeToServerDocuments.mock.calls[0][0];
      expect(data.vision).toEqual({ enabled: expected });
    }
  });

  it("falls through to the PDFLoader chain when the pipeline errors or times out", async () => {
    execFile.mockImplementation((cmd, args, opts, cb) =>
      cb(Object.assign(new Error("timed out"), { killed: true }))
    );
    const res = await asPdf({
      fullFilePath: "/tmp/a.pdf",
      filename: "a.pdf",
      options: { vision: { enabled: true }, absolutePath: true },
    });
    expect(res.success).toBe(false); // empty fallback docs in this mock, but no throw
    expect(res.reason).toMatch(/No text content/);
  });
});

describe("buildPipelineArgs", () => {
  it("only treats enabled === true as on", () => {
    expect(buildPipelineArgs("s", "f", { vision: { enabled: true } })[3]).toBe("on");
    expect(buildPipelineArgs("s", "f", { vision: { enabled: "true" } })[3]).toBe("off");
    expect(buildPipelineArgs("s", "f")[3]).toBe("off");
  });
});

describe("resolveVisionTimeoutMs", () => {
  const candidates = ["/config/app_config.json", "/repo/config/app_config.json"];
  const reader = (map) => (p) => {
    if (!(p in map)) throw new Error("ENOENT");
    return JSON.stringify(map[p]);
  };

  it("reads the container config first", () => {
    const readFile = reader({
      "/config/app_config.json": { vision: { overall_timeout_ms: 111 } },
      "/repo/config/app_config.json": { vision: { overall_timeout_ms: 222 } },
    });
    expect(resolveVisionTimeoutMs({ env: {}, candidates, readFile })).toBe(111);
  });

  it("falls back to the repo config path", () => {
    const readFile = reader({
      "/repo/config/app_config.json": { vision: { overall_timeout_ms: 222 } },
    });
    expect(resolveVisionTimeoutMs({ env: {}, candidates, readFile })).toBe(222);
  });

  it("env only overrides", () => {
    const readFile = reader({
      "/config/app_config.json": { vision: { overall_timeout_ms: 111 } },
    });
    expect(
      resolveVisionTimeoutMs({
        env: { VISION_OVERALL_TIMEOUT_MS: "5000" },
        candidates,
        readFile,
      })
    ).toBe(5000);
    expect(
      resolveVisionTimeoutMs({ env: { VISION_OVERALL_TIMEOUT_MS: "x" }, candidates, readFile })
    ).toBe(111);
  });

  it("uses the documented fallback when no config has the key", () => {
    expect(
      resolveVisionTimeoutMs({ env: {}, candidates, readFile: reader({}) })
    ).toBe(900000);
  });

  it("the real repo config resolves to the committed value", () => {
    expect(resolveVisionTimeoutMs({ env: {} })).toBe(900000);
  });
});
