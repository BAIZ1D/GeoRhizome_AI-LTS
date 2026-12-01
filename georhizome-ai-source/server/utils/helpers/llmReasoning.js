/**
 * Qwen3 reasoning (thinking) control for the local llama_cpp.server LLM.
 *
 * llama-cpp-python 0.3.19 renders the GGUF chat template without an
 * `enable_thinking` kwarg, so Qwen3 decides per request whether to emit
 * <think>. Observed in CI (16-14): Linux answers thought, Windows answers did
 * not, and the non-thinking answers dropped the key fact. The Qwen3 soft switch
 * ("/think" or "/no_think" in the latest system/user turn) is the only per-request
 * control the server honours, so it is appended from config `llm.reasoning`.
 */
const fs = require("fs");
const path = require("path");

const FALLBACK = { enabled: true, soft_switch: "/think" };

function resolveConfigPath() {
  const containerPath = "/config/app_config.json";
  if (fs.existsSync(containerPath)) return containerPath;
  return path.resolve(__dirname, "../../../../config/app_config.json");
}

/**
 * @param {string} [configPath] optional app_config.json path (tests)
 * @returns {{enabled:boolean, soft_switch:string}}
 */
function loadLlmReasoning(configPath) {
  let cfg = {};
  try {
    const p = configPath || resolveConfigPath();
    if (fs.existsSync(p))
      cfg = JSON.parse(fs.readFileSync(p, "utf-8"))?.llm?.reasoning || {};
  } catch {
    cfg = {};
  }
  const enabled =
    typeof cfg.enabled === "boolean" ? cfg.enabled : FALLBACK.enabled;
  const sw =
    typeof cfg.soft_switch === "string" && cfg.soft_switch.trim()
      ? cfg.soft_switch.trim()
      : FALLBACK.soft_switch;
  return { enabled, soft_switch: sw };
}

/**
 * Appends the soft switch to the user turn (Qwen3 reads it from the latest
 * user/system message). No-op when disabled or already present.
 * @param {string} userContent
 * @param {{enabled:boolean, soft_switch:string}} reasoning
 */
function applySoftSwitch(userContent, reasoning) {
  if (typeof userContent !== "string") return userContent;
  if (!reasoning?.enabled || !reasoning.soft_switch) return userContent;
  if (/(^|\s)\/(no_)?think(\s|$)/.test(userContent)) return userContent;
  return `${userContent} ${reasoning.soft_switch}`;
}

module.exports = { loadLlmReasoning, applySoftSwitch };
