const path = require("path");
const { resolvePythonExecutable } = require("../utils/resolvePython");

const root = path.join(path.sep, "repo");
const winPy = path.join(root, ".venv", "Scripts", "python.exe");
const posixPy = path.join(root, ".venv", "bin", "python3");

describe("resolvePythonExecutable", () => {
  it("prefers an existing PYTHON_PATH", () => {
    const got = resolvePythonExecutable({
      env: { PYTHON_PATH: "/x/py" },
      platform: "win32",
      exists: () => true,
      root,
    });
    expect(got).toBe("/x/py");
  });

  it("uses .venv/bin/python3 on posix", () => {
    for (const platform of ["linux", "darwin"]) {
      const got = resolvePythonExecutable({
        env: {},
        platform,
        exists: (p) => p === posixPy,
        root,
      });
      expect(got).toBe(posixPy);
    }
  });

  it("uses .venv/Scripts/python.exe on win32", () => {
    const got = resolvePythonExecutable({
      env: {},
      platform: "win32",
      exists: (p) => p === winPy,
      root,
    });
    expect(got).toBe(winPy);
  });

  it("falls back to system python by platform", () => {
    const base = { env: {}, exists: () => false, root };
    expect(resolvePythonExecutable({ ...base, platform: "linux" })).toBe(
      "python3"
    );
    expect(resolvePythonExecutable({ ...base, platform: "win32" })).toBe(
      "python"
    );
  });

  it("ignores a nonexistent PYTHON_PATH", () => {
    const got = resolvePythonExecutable({
      env: { PYTHON_PATH: "/nope" },
      platform: "linux",
      exists: (p) => p === posixPy,
      root,
    });
    expect(got).toBe(posixPy);
  });
});
