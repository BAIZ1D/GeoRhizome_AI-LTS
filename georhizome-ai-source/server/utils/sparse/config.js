const fs = require("fs");
const path = require("path");

/**
 * Sparse encoder (SPLADE, port 8004) client config. All values come from
 * `app_config.json` -> `sparse`; these are documented fallbacks only:
 * enabled false, port 8004, max_input_chars 1024 (code points),
 * max_inputs_per_request 16, idle_unload_minutes 15, timeout_ms 5000 warm,
 * cold_timeout_ms 233000 (model load budget). Rebuild (Phase 13) fallbacks:
 * rebuild_page_size 128 rows per page, rebuild_max_inputs_per_request 4,
 * rebuild_timeout_ms 30000 (6x warm; ~1 s per batch of 2 at max_length 1024,
 * so 16 inputs would abort under the 5000 ms warm timeout). Base URL is never loopback:
 * env SPARSE_BASE_PATH, else host.docker.internal:<port>.
 */
const DEFAULTS = Object.freeze({
  enabled: false,
  port: 8004,
  max_input_chars: 1024,
  max_inputs_per_request: 16,
  idle_unload_minutes: 15,
  timeout_ms: 5000,
  cold_timeout_ms: 233000,
  rebuild_page_size: 128,
  rebuild_max_inputs_per_request: 4,
  rebuild_timeout_ms: 30000,
});

/**
 * Document-indexing encode settings (rebuild and upload): the bulk cap and
 * timeout. Live A3 (Phase 13): 16 inputs took 3 s warm but 23 s under swap,
 * aborting uploads at the 5000 ms warm timeout.
 */
function bulkEncodeConfig(cfg = loadSparseConfig()) {
  return {
    ...cfg,
    max_inputs_per_request: cfg.rebuild_max_inputs_per_request,
    timeout_ms: cfg.rebuild_timeout_ms,
  };
}

const CONFIG_PATHS = [
  "/config/app_config.json",
  path.resolve(__dirname, "../../../../config/app_config.json"),
];

function readAppConfig() {
  for (const p of CONFIG_PATHS) {
    try {
      if (fs.existsSync(p)) return JSON.parse(fs.readFileSync(p, "utf8"));
    } catch (e) {
      console.warn(`[Sparse] Could not read ${p}: ${e.message}`);
    }
  }
  return null;
}

function num(value, fallback) {
  const n = Number(value);
  return value !== null && value !== undefined && Number.isFinite(n)
    ? n
    : fallback;
}

function loadSparseConfig() {
  const s = readAppConfig()?.sparse || {};
  return {
    enabled: s.enabled === true,
    modelName: typeof s.model_name === "string" ? s.model_name : null,
    revision: typeof s.revision === "string" ? s.revision : null,
    port: num(s.port, DEFAULTS.port),
    max_input_chars: num(s.max_input_chars, DEFAULTS.max_input_chars),
    max_inputs_per_request: Math.max(
      1,
      num(s.max_inputs_per_request, DEFAULTS.max_inputs_per_request)
    ),
    idle_unload_minutes: num(
      s.idle_unload_minutes,
      DEFAULTS.idle_unload_minutes
    ),
    timeout_ms: num(s.timeout_ms, DEFAULTS.timeout_ms),
    cold_timeout_ms: num(s.cold_timeout_ms, DEFAULTS.cold_timeout_ms),
    rebuild_page_size: Math.max(
      1,
      num(s.rebuild_page_size, DEFAULTS.rebuild_page_size)
    ),
    rebuild_max_inputs_per_request: Math.max(
      1,
      num(
        s.rebuild_max_inputs_per_request,
        DEFAULTS.rebuild_max_inputs_per_request
      )
    ),
    rebuild_timeout_ms: num(s.rebuild_timeout_ms, DEFAULTS.rebuild_timeout_ms),
  };
}

/** Base URL ending in /v1 (no trailing slash). */
function resolveBaseUrl(cfg = loadSparseConfig()) {
  const env = process.env.SPARSE_BASE_PATH;
  if (env) return env.replace(/\/+$/, "");
  return `http://host.docker.internal:${num(cfg.port, DEFAULTS.port)}/v1`;
}

function resolveHealthUrl(cfg = loadSparseConfig()) {
  return `${resolveBaseUrl(cfg).replace(/\/v1$/, "")}/health`;
}

function resolveHubUrl() {
  return (
    process.env.HARDWARE_SERVER_URL || "http://host.docker.internal:8002"
  ).replace(/\/+$/, "");
}

module.exports = {
  DEFAULTS,
  CONFIG_PATHS,
  readAppConfig,
  num,
  loadSparseConfig,
  bulkEncodeConfig,
  resolveBaseUrl,
  resolveHealthUrl,
  resolveHubUrl,
};
