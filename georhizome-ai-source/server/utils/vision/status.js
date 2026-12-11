/**
 * Workspace image-understanding toggle resolution (D2, D10, D11, R4).
 * null/undefined follows the global default app_config.vision.enabled
 * (default ON when the block or file is missing).
 */
const fs = require("fs");
const path = require("path");

function resolveConfigPath() {
  const containerPath = "/config/app_config.json";
  if (fs.existsSync(containerPath)) return containerPath;
  return path.resolve(__dirname, "../../../../config/app_config.json");
}

/** @returns {boolean} global default, ON unless explicitly false */
function globalDefault(configPath) {
  try {
    const cfg = JSON.parse(
      fs.readFileSync(configPath || resolveConfigPath(), "utf-8")
    );
    return cfg?.vision?.enabled !== false;
  } catch {
    return true;
  }
}

/**
 * @param {boolean|string|null|undefined} value workspace.imageUnderstanding
 * @param {string} [configPath] optional app_config.json path (tests)
 * @returns {boolean}
 */
function effectiveImageUnderstanding(value, configPath) {
  if (value === true || value === "true") return true;
  if (value === false || value === "false") return false;
  return globalDefault(configPath);
}

/**
 * @param {{imageUnderstanding?: boolean|null}[]} workspaces
 * @returns {boolean} true if any effective value is on; empty follows default
 */
function anyWorkspaceOn(workspaces = [], configPath) {
  if (!Array.isArray(workspaces) || workspaces.length === 0)
    return globalDefault(configPath);
  return workspaces.some((w) =>
    effectiveImageUnderstanding(w?.imageUnderstanding, configPath)
  );
}

/**
 * Resolve the flag for a comma-separated slug string (or array). Unknown
 * slugs are ignored; no valid workspace falls back to the global default (T-21-20).
 * @param {string|string[]} slugs
 * @returns {Promise<boolean>}
 */
async function resolveVisionForSlugs(slugs = "", configPath) {
  try {
    const list = (Array.isArray(slugs) ? slugs : String(slugs || "").split(","))
      .map((s) => String(s).trim().toLowerCase())
      .filter(Boolean);
    if (list.length === 0) return globalDefault(configPath);
    const { Workspace } = require("../../models/workspace");
    const workspaces = await Workspace.where({ slug: { in: list } });
    return anyWorkspaceOn(workspaces, configPath);
  } catch {
    return globalDefault(configPath);
  }
}

module.exports = {
  effectiveImageUnderstanding,
  anyWorkspaceOn,
  resolveVisionForSlugs,
};
