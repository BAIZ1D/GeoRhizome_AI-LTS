const fs = require("fs");
const os = require("os");
const path = require("path");
const {
  loadLlmReasoning,
  applySoftSwitch,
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
    expect(loadLlmReasoning(p)).toEqual(off);
  });

  test("falls back to thinking on when config lacks the block", () => {
    const on = { enabled: true, soft_switch: "/think" };
    expect(loadLlmReasoning(writeCfg({ llm: {} }))).toEqual(on);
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
    });
  });

  test("applySoftSwitch appends once and respects disabled/explicit switches", () => {
    const on = { enabled: true, soft_switch: "/think" };
    expect(applySoftSwitch("質問です", on)).toBe("質問です /think");
    expect(applySoftSwitch("質問です /no_think", on)).toBe("質問です /no_think");
    const off = { enabled: false, soft_switch: "/think" };
    expect(applySoftSwitch("質問です", off)).toBe("質問です");
    expect(applySoftSwitch(["array"], on)).toEqual(["array"]);
  });
});
