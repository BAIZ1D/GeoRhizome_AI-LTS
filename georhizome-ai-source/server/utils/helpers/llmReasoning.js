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

const FALLBACK = { enabled: true, soft_switch: "/think", forced_open: false };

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
  let template = {};
  try {
    const p = configPath || resolveConfigPath();
    if (fs.existsSync(p)) {
      const llm = JSON.parse(fs.readFileSync(p, "utf-8"))?.llm || {};
      cfg = llm.reasoning || {};
      template = llm.chat_template || {};
    }
  } catch {
    cfg = {};
    template = {};
  }
  const enabled =
    typeof cfg.enabled === "boolean" ? cfg.enabled : FALLBACK.enabled;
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
    return "上の文脈だけを根拠に、日本語で答えてください。根拠となる文を文脈から一字一句そのまま「」で引用し、続けてその引用が質問にどう答えているかを日本語の完全な文で1〜2文で説明してください。引用だけで終わらせないでください。出典を示す場合も日本語で（1ページ）のように書いてください。回答は思考の中ではなく、思考を終えた後の本文に必ず書いてください。\n";
  return "Answer only from the context above, in English. Quote the supporting sentence from the context verbatim, then explain in 1-2 full sentences how it answers the question; answer with full sentences, not just the quote. Write any page citation in English, e.g. (page 1). Always write the answer after you finish thinking, not inside the thinking.\n";
}

module.exports = {
  loadLlmReasoning,
  applySoftSwitch,
  groundingReminder,
  restoreThinkOpen,
};
