const fs = require("fs");
const os = require("os");
const path = require("path");
const {
  loadLlmReasoning,
  applySoftSwitch,
  groundingReminder,
  REFUSAL,
  restoreThinkOpen,
  reasoningApplies,
} = require("../../utils/helpers/llmReasoning");

function writeCfg(obj) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "llmr-"));
  const p = path.join(dir, "app_config.json");
  fs.writeFileSync(p, JSON.stringify(obj));
  return p;
}

describe("llmReasoning", () => {
  test("reads llm.reasoning from config", () => {
    const off = { enabled: false, soft_switch: "/no_think" };
    const p = writeCfg({ llm: { reasoning: off } });
    expect(loadLlmReasoning(p)).toEqual({ ...off, forced_open: false });
  });

  test("falls back to thinking on when config lacks the block", () => {
    const on = { enabled: true, soft_switch: "/think" };
    expect(loadLlmReasoning(writeCfg({ llm: {} }))).toEqual({
      ...on,
      forced_open: false,
    });
    expect(loadLlmReasoning("/nonexistent/app_config.json").enabled).toBe(true);
  });

  test("repo config enables thinking", () => {
    const repoCfg = path.resolve(
      __dirname,
      "../../../../config/app_config.json"
    );
    expect(fs.existsSync(repoCfg)).toBe(true);
    expect(loadLlmReasoning(repoCfg)).toEqual({
      enabled: true,
      soft_switch: "/think",
      forced_open: true,
    });
  });

  test("forced_open needs reasoning.forced_open and a chat_template file", () => {
    const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "rsn-"));
    const write = (llm) => {
      const p = path.join(tmp, `c${Math.random()}.json`);
      fs.writeFileSync(p, JSON.stringify({ llm }));
      return p;
    };
    const tpl = { hf_tokenizer_config: "chat_templates/x.json" };
    expect(
      loadLlmReasoning(write({ reasoning: { forced_open: true } })).forced_open
    ).toBe(false);
    expect(
      loadLlmReasoning(
        write({ reasoning: { forced_open: true }, chat_template: tpl })
      ).forced_open
    ).toBe(true);
    expect(
      loadLlmReasoning(
        write({
          reasoning: { forced_open: true },
          chat_template: { ...tpl, enabled: false },
        })
      ).forced_open
    ).toBe(false);
    expect(
      loadLlmReasoning(
        write({
          reasoning: { enabled: false, forced_open: true },
          chat_template: tpl,
        })
      ).forced_open
    ).toBe(false);
  });

  test("restoreThinkOpen balances a template-opened think block", () => {
    const on = { forced_open: true };
    expect(restoreThinkOpen("推論</think>\n\n答え", on)).toBe(
      "<think>推論</think>\n\n答え"
    );
    expect(restoreThinkOpen("<think>a</think>b", on)).toBe("<think>a</think>b");
    expect(restoreThinkOpen("答えのみ", on)).toBe("答えのみ");
    expect(restoreThinkOpen("a</think>b", { forced_open: false })).toBe(
      "a</think>b"
    );
  });

  test("applySoftSwitch appends once and respects disabled/explicit switches", () => {
    const on = { enabled: true, soft_switch: "/think" };
    expect(applySoftSwitch("質問です", on)).toBe("質問です /think");
    expect(applySoftSwitch("質問です /no_think", on)).toBe(
      "質問です /no_think"
    );
    const off = { enabled: false, soft_switch: "/think" };
    expect(applySoftSwitch("質問です", off)).toBe("質問です");
    expect(applySoftSwitch(["array"], on)).toEqual(["array"]);
  });

  test("groundingReminder uses only the question's language", () => {
    const ja = groundingReminder("冒頭の一文は？");
    expect(/日本語で答えて/.test(ja)).toBe(true);
    expect(/[A-Za-z]/.test(ja)).toBe(false);
    const en = groundingReminder("Who is the narrator?");
    expect(/in English/.test(en)).toBe(true);
    expect(/[\u3040-\u30ff]/.test(en)).toBe(false);
  });
  test("REFUSAL constants match the shared config file and reminders carry them", () => {
    const j = JSON.parse(
      fs.readFileSync(
        path.resolve(__dirname, "../../../../config/refusal_phrases.json"),
        "utf-8"
      )
    );
    expect(REFUSAL).toEqual(j);
    expect(REFUSAL.ja).toBe("資料に記載がありません");
    expect(REFUSAL.en).toBe("This is not stated in the documents.");
    expect(groundingReminder("冒頭は？")).toContain("「資料に記載がありません」");
    expect(groundingReminder("Who?")).toContain(REFUSAL.en);
  });
  test("groundingReminder stays short: sentences + same-language citation, no output-structure plan", () => {
    const ja = groundingReminder("冒頭の一文は？");
    expect(ja).toMatch(/日本語の文で/);
    expect(ja).toMatch(/ページ/);
    expect(ja).not.toMatch(/思考/);
    expect(ja).not.toMatch(/例[:：]/);
    const en = groundingReminder("Who is the narrator?");
    expect(en).toMatch(/full sentences/);
    expect(en).not.toMatch(/thinking/);
  });

  test("non-thinking active model: no soft switch, no forced <think>", () => {
    const repoCfg = JSON.parse(
      fs.readFileSync(
        path.resolve(__dirname, "../../../../config/app_config.json"),
        "utf-8"
      )
    );
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), "rsn-am-"));
    const p = path.join(dir, "app_config.json");
    fs.writeFileSync(p, JSON.stringify(repoCfg));
    const am = (model_id) =>
      fs.writeFileSync(
        path.join(dir, "active_models.json"),
        JSON.stringify({ generative: { model_id, name: model_id } })
      );
    am("dahara1/Qwen2.5-1.5B-Instruct-gguf-japanese-imatrix-128K");
    const r = loadLlmReasoning(p);
    expect(r).toMatchObject({ enabled: false, forced_open: false });
    expect(applySoftSwitch("質問", r)).toBe("質問");
    expect(restoreThinkOpen("答え", r)).toBe("答え");
    am("Q8_0-00001-of-00002.gguf");
    expect(loadLlmReasoning(p)).toMatchObject({
      enabled: true,
      forced_open: true,
    });
    // llm_runtime.json (from the GGUF's own template) wins over name patterns.
    const rt = (thinking) =>
      fs.writeFileSync(
        path.join(dir, "llm_runtime.json"),
        JSON.stringify({ model_file: "x.gguf", thinking })
      );
    rt(false);
    expect(loadLlmReasoning(p)).toMatchObject({
      enabled: false,
      forced_open: false,
    });
    am("dahara1/Qwen2.5-1.5B-Instruct-gguf-japanese-imatrix-128K");
    rt(true);
    expect(loadLlmReasoning(p)).toMatchObject({
      enabled: true,
      forced_open: true,
    });
  });

  test("reasoningApplies patterns", () => {
    const llm = {
      repo_id: "webbigdata/Qwen3-0.6B_WBD",
      filename: "Q8_0-00001-of-00002.gguf",
    };
    expect(reasoningApplies(llm, ["Q8_0-00001-of-00002.gguf"])).toBe(true);
    expect(reasoningApplies(llm, ["Qwen/Qwen3-8B-GGUF"])).toBe(true);
    expect(reasoningApplies(llm, ["dahara1/Qwen2.5-1.5B-Instruct"])).toBe(
      false
    );
    expect(
      reasoningApplies({ ...llm, reasoning: { models: ["swallow"] } }, [
        "tokyotech-llm/Llama-3.1-Swallow-8B",
      ])
    ).toBe(true);
    expect(reasoningApplies({}, [])).toBe(true);
  });
});
