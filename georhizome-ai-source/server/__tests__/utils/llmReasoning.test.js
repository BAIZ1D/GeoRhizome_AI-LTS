const fs = require("fs");
const os = require("os");
const path = require("path");
const {
  loadLlmReasoning,
  applySoftSwitch,
  groundingReminder,
  restoreThinkOpen,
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
  test("groundingReminder demands full sentences and same-language citation", () => {
    const ja = groundingReminder("冒頭の一文は？");
    expect(ja).toMatch(/文で説明/);
    expect(ja).toMatch(/引用だけ/);
    expect(ja).toMatch(/ページ/);
    expect(ja).toMatch(/思考を終えた後/);
    expect(ja).not.toMatch(/例[:：]/);
    const en = groundingReminder("Who is the narrator?");
    expect(en).toMatch(/full sentences/);
    expect(en).toMatch(/not just the quote/);
    expect(en).toMatch(/after you finish thinking/);
  });
});
