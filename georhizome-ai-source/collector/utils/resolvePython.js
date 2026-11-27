const fs = require("fs");
const path = require("path");

/**
 * Resolve the Python executable used for the OCR child process.
 * Order: PYTHON_PATH -> repo .venv (Scripts\python.exe on win32,
 * bin/python3 elsewhere) -> system python.
 */
function resolvePythonExecutable({
  env = process.env,
  platform = process.platform,
  exists = fs.existsSync,
  root = path.resolve(__dirname, "../../.."),
} = {}) {
  if (env.PYTHON_PATH && exists(env.PYTHON_PATH)) return env.PYTHON_PATH;
  const isWin = platform === "win32";
  const venvPython = isWin
    ? path.join(root, ".venv", "Scripts", "python.exe")
    : path.join(root, ".venv", "bin", "python3");
  if (exists(venvPython)) return venvPython;
  return isWin ? "python" : "python3";
}

module.exports = { resolvePythonExecutable };
