const fs = require("fs");
const os = require("os");
const path = require("path");
const {
  effectiveImageUnderstanding,
  anyWorkspaceOn,
} = require("../../../utils/vision/status");

function cfg(obj) {
  const p = path.join(
    fs.mkdtempSync(path.join(os.tmpdir(), "vis-")),
    "app_config.json"
  );
  fs.writeFileSync(p, JSON.stringify(obj));
  return p;
}

describe("effectiveImageUnderstanding", () => {
  const on = cfg({ vision: { enabled: true } });
  const off = cfg({ vision: { enabled: false } });
  const none = cfg({});
  test("explicit values win", () => {
    expect(effectiveImageUnderstanding(true, off)).toBe(true);
    expect(effectiveImageUnderstanding("true", off)).toBe(true);
    expect(effectiveImageUnderstanding(false, on)).toBe(false);
    expect(effectiveImageUnderstanding("false", on)).toBe(false);
  });
  test("null follows global default", () => {
    expect(effectiveImageUnderstanding(null, on)).toBe(true);
    expect(effectiveImageUnderstanding(undefined, none)).toBe(true);
    expect(effectiveImageUnderstanding(null, off)).toBe(false);
  });
  test("missing config file -> ON", () => {
    expect(effectiveImageUnderstanding(null, "/nonexistent/x.json")).toBe(true);
  });
});

describe("anyWorkspaceOn", () => {
  const on = cfg({ vision: { enabled: true } });
  const off = cfg({ vision: { enabled: false } });
  test("any on", () => {
    expect(
      anyWorkspaceOn(
        [{ imageUnderstanding: false }, { imageUnderstanding: true }],
        off
      )
    ).toBe(true);
  });
  test("all off", () => {
    expect(anyWorkspaceOn([{ imageUnderstanding: false }], on)).toBe(false);
  });
  test("null member follows default", () => {
    expect(anyWorkspaceOn([{ imageUnderstanding: null }], on)).toBe(true);
    expect(anyWorkspaceOn([{ imageUnderstanding: null }], off)).toBe(false);
  });
  test("empty follows default", () => {
    expect(anyWorkspaceOn([], on)).toBe(true);
    expect(anyWorkspaceOn([], off)).toBe(false);
  });
});
