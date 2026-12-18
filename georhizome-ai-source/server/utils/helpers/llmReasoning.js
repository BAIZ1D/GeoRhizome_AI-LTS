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

const REFUSAL_FALLBACK = {
  ja: "資料に記載がありません",
  en: "This is not stated in the documents.",
};

/** Shared with the CI QA scorer; /config (container) then repo config/. */
function loadRefusal() {
  const candidates = [
    "/config/refusal_phrases.json",
    path.resolve(__dirname, "../../../../config/refusal_phrases.json"),
  ];
  for (const p of candidates) {
    try {
      if (!fs.existsSync(p)) continue;
      const j = JSON.parse(fs.readFileSync(p, "utf-8"));
      if (typeof j?.ja === "string" && typeof j?.en === "string")
        return { ja: j.ja, en: j.en };
    } catch {
      /* fall through to fallback */
    }
  }
  return { ...REFUSAL_FALLBACK };
}

const REFUSAL = loadRefusal();

const FALLBACK = { enabled: true, soft_switch: "/think", forced_open: false };

function resolveConfigPath() {
  const containerPath = "/config/app_config.json";
  if (fs.existsSync(containerPath)) return containerPath;
  return path.resolve(__dirname, "../../../../config/app_config.json");
}

/**
 * thinking flag the launcher / Model Hub wrote to llm_runtime.json from the
 * served GGUF's own chat template (ram_profile.record_llm_runtime).
 * @returns {boolean|null}
 */
function recordedThinking(configPath) {
  try {
    const p = path.join(path.dirname(configPath), "llm_runtime.json");
    if (!fs.existsSync(p)) return null;
    const v = JSON.parse(fs.readFileSync(p, "utf-8"))?.thinking;
    return typeof v === "boolean" ? v : null;
  } catch {
    return null;
  }
}

// Fallback only (no llm_runtime.json): mirrors ram_profile FALLBACK_THINKING_MODELS.
const FALLBACK_THINKING_MODELS = ["qwen3"];

function activeGenerativeIds(configPath) {
  try {
    const p = path.join(path.dirname(configPath), "active_models.json");
    if (!fs.existsSync(p)) return [];
    const gen = JSON.parse(fs.readFileSync(p, "utf-8"))?.generative || {};
    return [gen.model_id, gen.name].filter(Boolean).map(String);
  } catch {
    return [];
  }
}

/**
 * Mirrors ram_profile.reasoning_applies: true when the served LLM is a
 * thinking model (llm.reasoning.models patterns, default qwen3). The shipped
 * GGUF is named only by its shard file, so llm.filename counts as llm.repo_id.
 * @param {object} llm app_config.llm
 * @param {string[]} ids active generative model_id/name
 */
function reasoningApplies(llm = {}, ids = []) {
  const pats =
    Array.isArray(llm?.reasoning?.models) && llm.reasoning.models.length
      ? llm.reasoning.models
      : FALLBACK_THINKING_MODELS;
  let list = ids.filter(Boolean).map(String);
  if (!list.length)
    list = [llm?.model_name, llm?.repo_id].filter(Boolean).map(String);
  if (!list.length) return true; // nothing configured: keep the Qwen3 default
  const defaultFile = path.basename(String(llm?.filename || ""));
  if (
    defaultFile &&
    llm?.repo_id &&
    list.some((i) => path.basename(i) === defaultFile)
  )
    list.push(String(llm.repo_id));
  const low = list.map((i) => i.toLowerCase());
  return pats.some(
    (p) => p && low.some((i) => i.includes(String(p).toLowerCase()))
  );
}

/**
 * @param {string} [configPath] optional app_config.json path (tests)
 * @returns {{enabled:boolean, soft_switch:string, forced_open:boolean}}
 */
function loadLlmReasoning(configPath) {
  let cfg = {};
  let template = {};
  let thinking = true;
  try {
    const p = configPath || resolveConfigPath();
    if (fs.existsSync(p)) {
      const llm = JSON.parse(fs.readFileSync(p, "utf-8"))?.llm || {};
      cfg = llm.reasoning || {};
      template = llm.chat_template || {};
      const recorded = recordedThinking(p);
      thinking =
        typeof recorded === "boolean"
          ? recorded
          : reasoningApplies(llm, activeGenerativeIds(p));
    }
  } catch {
    cfg = {};
    template = {};
  }
  // Non-thinking models (Qwen2.5, Llama, ...) get no soft switch and no
  // forced-open <think>; the launcher serves them with their GGUF template.
  const enabled =
    thinking &&
    (typeof cfg.enabled === "boolean" ? cfg.enabled : FALLBACK.enabled);
  const sw =
    typeof cfg.soft_switch === "string" && cfg.soft_switch.trim()
      ? cfg.soft_switch.trim()
      : FALLBACK.soft_switch;
  // forced_open: the launcher's chat template (llm.chat_template) already ends
  // the prompt with "<think>\n", so the completion starts inside the reasoning
  // block and carries only the closing </think>.
  const forced_open =
    enabled &&
    cfg.forced_open === true &&
    template?.enabled !== false &&
    typeof template?.hf_tokenizer_config === "string" &&
    template.hf_tokenizer_config.trim().length > 0;
  return { enabled, soft_switch: sw, forced_open };
}

/**
 * Restores the opening <think> the template put in the prompt, so stored and
 * displayed text has a balanced <think>..</think> block.
 * @param {string} text completion content
 * @param {{forced_open?:boolean}} reasoning
 */
function restoreThinkOpen(text, reasoning) {
  if (typeof text !== "string" || !reasoning?.forced_open) return text;
  if (/<think>/i.test(text) || !/<\/think>/i.test(text)) return text;
  return `<think>${text}`;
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

const JA_RE = /[\u3040-\u30ff\u3400-\u9fff]/;

/**
 * Post-context reminder written in the question's language. A bilingual/English
 * reminder right before generation pulled Japanese questions into English
 * answers (16-14 run 46578667083), so only one language is ever emitted.
 * @param {string|Array} userPrompt
 */
function groundingReminder(userPrompt) {
  const text = Array.isArray(userPrompt)
    ? userPrompt.map((p) => p?.text || "").join(" ")
    : String(userPrompt || "");
  if (JA_RE.test(text))
    return `上の文脈だけを根拠に、日本語で答えてください。根拠となる文を文脈から一字一句そのまま「」で引用し、その後に日本語の文で簡潔に答えてください。出典は（1ページ）のように日本語で書いてください。文脈に答えがなければ「${REFUSAL.ja}」と答えてください。\n`;
  return `Answer only from the context above, in English. Quote the supporting sentence from the context verbatim, then answer briefly in full sentences. Write any page citation in English, e.g. (page 1). If the context has no answer, reply "${REFUSAL.en}"\n`;
}

module.exports = {
  REFUSAL,
  loadLlmReasoning,
  reasoningApplies,
  applySoftSwitch,
  groundingReminder,
  restoreThinkOpen,
};
