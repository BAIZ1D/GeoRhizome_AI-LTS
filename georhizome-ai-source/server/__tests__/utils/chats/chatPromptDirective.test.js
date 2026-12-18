/* eslint-env jest */
jest.mock("../../../models/systemSettings", () => ({
  SystemSettings: { saneDefaultSystemPrompt: "BASE" },
}));
jest.mock("../../../models/systemPromptVariables", () => ({
  SystemPromptVariables: { expandSystemPromptVariables: async (p) => p },
}));
const { chatPrompt } = require("../../../utils/chats");

describe("chatPrompt system directive", () => {
  test("requires 1-2 full sentences explaining the quote, same-language citation", async () => {
    const p = await chatPrompt(null);
    expect(p).toMatch(/1-2 (complete|full) sentences/);
    expect(p).toMatch(/never reply with only the quote/i);
    expect(p).toMatch(/citation/i);
    expect(p).toMatch(/ページ/);
    expect(p).not.toMatch(/Example/i);
  });

  test("instructs exact refusal phrases and stays short", async () => {
    const p = await chatPrompt(null);
    expect(p).toContain("「資料に記載がありません」");
    expect(p).toContain('"This is not stated in the documents."');
    expect(p).toMatch(/verbatim/);
    expect(p).toMatch(/EXACT SAME LANGUAGE/);
    // pre-change directive was 719 chars incl. "BASE\n\n"; keep within +120
    expect(p.length).toBeLessThan(719 + 120);
  });
});
