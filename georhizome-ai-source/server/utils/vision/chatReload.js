/**
 * R1: chat LLM (:8003) lifecycle around the vision model.
 *
 * The vision supervisor stops :8003 before loading the VLM and never restores it. So:
 *  - while the VLM is resident (fresh busy marker, or the vision service reports busy)
 *    chat gets a clear unavailable message (VisionBusyError) instead of a raw connection error;
 *  - the first chat after the VLM unloads asks the hardware hub to serve the generative
 *    model again (single-flight) and waits for it (cold start), then proceeds.
 * Healthy chats pay at most one cheap, cached health check, and only after a connection failure.
 *
 * Config (fallbacks documented here, no loopback defaults):
 *   app_config.json vision.busy_marker_path / busy_marker_stale_seconds / base_url,
 *   llm.cold_start_timeout_ms (180000), llm.health_cache_ms (5000);
 *   env GENERIC_OPEN_AI_BASE_PATH (chat LLM), HARDWARE_SERVER_URL (host.docker.internal:8002),
 *   VISION_BASE_PATH (override of vision.base_url).
 */
const fs = require("fs");
const os = require("os");
const path = require("path");

const BUSY_MESSAGE =
  "画像理解の処理中のため、チャットは一時的に利用できません。しばらくしてからもう一度お試しください。 / Chat is temporarily unavailable while images are being processed. Please retry shortly.";

const FALLBACKS = {
  busyMarkerPath: "~/.georhizome/storage/vision.busy",
  busyMarkerStaleSeconds: 60,
  coldStartTimeoutMs: 180000,
  healthCacheMs: 5000,
  pollIntervalMs: 2000,
  healthTimeoutMs: 3000,
  hardwareServerUrl: "http://host.docker.internal:8002",
};

class VisionBusyError extends Error {
  constructor(message = BUSY_MESSAGE) {
    super(message);
    this.name = "VisionBusyError";
    this.code = "VISION_BUSY";
  }
}

const CONFIG_FILES = (name) => [
  `/config/${name}`,
  path.resolve(__dirname, `../../../../config/${name}`),
];

function readConfig(name, deps) {
  for (const p of deps.configPaths?.[name] || CONFIG_FILES(name)) {
    try {
      return JSON.parse(deps.fs.readFileSync(p, "utf-8"));
    } catch {
      // try the next location
    }
  }
  return {};
}

function expandHome(p) {
  return p.startsWith("~") ? path.join(os.homedir(), p.slice(1)) : p;
}

function settings(deps) {
  const app = readConfig("app_config.json", deps);
  const v = app.vision || {};
  const llm = app.llm || {};
  const num = (x, d) =>
    Number.isFinite(Number(x)) && Number(x) > 0 ? Number(x) : d;
  return {
    markerPath: expandHome(
      String(v.busy_marker_path || FALLBACKS.busyMarkerPath)
    ),
    staleSeconds: num(
      v.busy_marker_stale_seconds,
      FALLBACKS.busyMarkerStaleSeconds
    ),
    visionBase: String(
      process.env.VISION_BASE_PATH || v.base_url || ""
    ).replace(/\/$/, ""),
    coldTimeoutMs: num(llm.cold_start_timeout_ms, FALLBACKS.coldStartTimeoutMs),
    healthCacheMs: num(llm.health_cache_ms, FALLBACKS.healthCacheMs),
  };
}

function markerFresh(s, deps) {
  try {
    const st = deps.fs.statSync(s.markerPath);
    return (deps.now() - st.mtimeMs) / 1000 <= s.staleSeconds;
  } catch {
    return false;
  }
}

async function fetchJson(
  deps,
  url,
  options = {},
  timeoutMs = FALLBACKS.healthTimeoutMs
) {
  const res = await deps.fetch(url, {
    ...options,
    signal: AbortSignal.timeout(timeoutMs),
  });
  let body = null;
  try {
    body = await res.json();
  } catch {
    body = null;
  }
  return { ok: res.ok, status: res.status, body };
}

function llmBase() {
  return String(process.env.GENERIC_OPEN_AI_BASE_PATH || "").replace(/\/$/, "");
}

async function llmHealthy(deps) {
  const base = llmBase();
  if (!base) return false;
  try {
    const r = await fetchJson(deps, `${base}/models`);
    return r.ok;
  } catch {
    return false;
  }
}

async function visionServiceBusy(s, deps) {
  if (!s.visionBase) return false;
  try {
    const r = await fetchJson(deps, `${s.visionBase}/health`);
    return !!(r.ok && (r.body?.busy === true || r.body?.loaded === true));
  } catch {
    return false;
  }
}

function generativeTarget(deps) {
  const active = readConfig("active_models.json", deps).generative || {};
  const llm = readConfig("app_config.json", deps).llm || {};
  return {
    model_id: active.model_id || llm.model_name,
    quant: active.quant || undefined,
  };
}

const state = { healthyUntil: 0, reload: null };

const defaultDeps = () => ({
  fs,
  fetch: (...a) => fetch(...a),
  now: () => Date.now(),
  sleep: (ms) => new Promise((r) => setTimeout(r, ms)),
});

async function reloadChatLlm(s, deps) {
  const hub = String(
    process.env.HARDWARE_SERVER_URL || FALLBACKS.hardwareServerUrl
  ).replace(/\/$/, "");
  const target = generativeTarget(deps);
  const res = await fetchJson(
    deps,
    `${hub}/hardware/serve`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ category: "generative", ...target }),
    },
    30000
  );
  if (!res.ok || res.body?.status === "error")
    throw new Error(
      `チャットモデルの再読み込みに失敗しました / Failed to reload the chat model (${res.body?.error || res.status})`
    );
  const deadline = deps.now() + s.coldTimeoutMs;
  while (deps.now() < deadline) {
    if (markerFresh(s, deps)) throw new VisionBusyError();
    if (await llmHealthy(deps)) {
      state.healthyUntil = deps.now() + s.healthCacheMs;
      return;
    }
    await deps.sleep(FALLBACKS.pollIntervalMs);
  }
  throw new Error(
    "チャットモデルの起動がタイムアウトしました。もう一度お試しください。 / The chat model did not start in time. Please retry."
  );
}

/**
 * Resolves when :8003 answers. Throws VisionBusyError while the VLM is resident.
 * Call it when a chat request failed to connect.
 */
async function ensureChatLlmAvailable(overrides = {}) {
  const deps = { ...defaultDeps(), ...overrides };
  const s = settings(deps);
  if (markerFresh(s, deps)) throw new VisionBusyError();
  if (deps.now() < state.healthyUntil) return;
  if (await llmHealthy(deps)) {
    state.healthyUntil = deps.now() + s.healthCacheMs;
    return;
  }
  // :8003 is down. The marker file may be invisible from a container: ask the vision service.
  if (await visionServiceBusy(s, deps)) throw new VisionBusyError();
  if (!state.reload) {
    state.reload = reloadChatLlm(s, deps).finally(() => {
      state.reload = null;
    });
  }
  return state.reload;
}

function isConnectionError(e) {
  if (!e) return false;
  if (e.status) return false; // an HTTP answer: the server is up
  const text = `${e.name || ""} ${e.message || ""} ${e.cause?.code || ""} ${e.code || ""}`;
  return /APIConnection|ECONNREFUSED|ECONNRESET|ENOTFOUND|EHOSTUNREACH|fetch failed|Connection error/i.test(
    text
  );
}

function resetForTests() {
  state.healthyUntil = 0;
  state.reload = null;
}

module.exports = {
  BUSY_MESSAGE,
  VisionBusyError,
  ensureChatLlmAvailable,
  isConnectionError,
  resetForTests,
};
