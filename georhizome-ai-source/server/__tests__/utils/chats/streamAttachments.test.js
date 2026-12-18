jest.mock("../../../utils/chats", () => ({ sourceIdentifier: () => "" }));
const {
  selectForPrompt,
} = require("../../../utils/attachmentContext/chatBudget");
const {
  loadAttachmentConfig,
} = require("../../../utils/attachmentContext/config");
const rerankerClient = require("../../../utils/rerankerClient");
const { messageArrayCompressor } = require("../../../utils/helpers/chat");
const { TokenManager } = require("../../../utils/helpers/tiktoken");

const WINDOW = 5600;
function lawText(articles = 142) {
  const filler =
    "この条項は適用範囲および手続きに関する事項を定めるものである。".repeat(4);
  let t = "";
  for (let i = 1; i <= articles; i++) {
    if (i % 20 === 1) t += `<!-- Page ${Math.ceil(i / 20)} -->\n`;
    t += `**第${i}条**\n${filler}\n\n`;
  }
  return t;
}

const llm = {
  model: "x",
  promptWindowLimit: () => WINDOW,
  limits: { history: 840, system: 840, user: 3920 },
  constructPrompt: ({ systemPrompt, contextTexts, userPrompt }) => [
    {
      role: "system",
      content:
        systemPrompt +
        (contextTexts.length
          ? "\nContext:\n" +
            contextTexts
              .map((t, i) => `[CONTEXT ${i}]:\n${t}\n[END CONTEXT ${i}]\n\n`)
              .join("")
          : ""),
    },
    { role: "user", content: userPrompt },
  ],
};

describe("stream attachment budgeting", () => {
  beforeEach(() => {
    rerankerClient._resetWarmState();
    jest.spyOn(console, "warn").mockImplementation(() => {});
    jest.spyOn(console, "log").mockImplementation(() => {});
  });
  afterEach(() => jest.restoreAllMocks());

  const build = (attTexts) =>
    llm.constructPrompt({
      systemPrompt: "SYSTEM ".repeat(100),
      userPrompt: "第五条の内容は？",
      contextTexts: attTexts,
    });
  const files = [{ name: "law.pdf", content: lawText() }];

  it("keeps assembled prompt under the compressor threshold; compressMessages is pass-through", async () => {
    global.fetch = jest.fn(async (_u, opts) => {
      const body = JSON.parse(opts.body);
      return {
        ok: true,
        json: async () => ({
          results: body.candidates.map((c, i) => ({
            id: c.id,
            text: c.text,
            score: -i,
          })),
        }),
      };
    });
    const sel = await selectForPrompt({
      files,
      query: "第五条の内容は？",
      window: WINDOW,
      buildMessages: build,
      model: "x",
    });
    const messages = build(sel.contextTexts);
    const stats = new TokenManager("x").statsFrom(messages);
    expect(stats + 600).toBeLessThan(WINDOW);
    const out = await messageArrayCompressor(
      llm,
      JSON.parse(JSON.stringify(messages)),
      []
    );
    expect(out).toEqual(messages);
    expect(JSON.stringify(out)).not.toContain("truncated for brevity");
  });

  it("reports notice code when reranker is down (head-only)", async () => {
    global.fetch = jest.fn(async () => {
      throw new Error("down");
    });
    const sel = await selectForPrompt({
      files,
      query: "第五条",
      window: WINDOW,
      buildMessages: build,
      model: "x",
    });
    expect(sel.notices).toContain("ATTACHMENT_HEAD_ONLY");
    expect(
      new TokenManager("x").statsFrom(build(sel.contextTexts)) + 600
    ).toBeLessThan(WINDOW);
  });

  it("re-selects when the first pass overshoots", async () => {
    const cfg = loadAttachmentConfig();
    let calls = 0;
    const selector = jest.fn(async ({ fixedTokens }) => {
      calls++;
      const n = calls === 1 ? 6000 : 100;
      return { contextTexts: ["あ".repeat(n)], sources: [], notices: [] };
    });
    await selectForPrompt({
      files,
      query: "q",
      window: WINDOW,
      buildMessages: build,
      cfg,
      selector,
      model: "x",
    });
    expect(selector).toHaveBeenCalledTimes(2);
    expect(selector.mock.calls[1][0].fixedTokens).toBeGreaterThan(
      selector.mock.calls[0][0].fixedTokens
    );
  });
});
