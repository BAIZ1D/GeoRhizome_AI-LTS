jest.mock("../../../utils/chats", () => ({ sourceIdentifier: () => "" }));
const {
  selectAttachmentContext,
  NOTICE,
} = require("../../../utils/attachmentContext");
const { countTokens } = require("../../../utils/attachmentContext/budget");
const rerankerClient = require("../../../utils/rerankerClient");
const { messageArrayCompressor } = require("../../../utils/helpers/chat");

function lawText(articles = 142) {
  const filler =
    "この条項は適用範囲および手続きに関する事項を定めるものである。".repeat(4);
  let t = "<!-- Page 1 -->\n前文 " + "序文。".repeat(250) + "\n\n";
  for (let i = 1; i <= articles; i++) {
    const page = Math.ceil(i / 20) + 1;
    if (i % 20 === 1) t += `<!-- Page ${page} -->\n`;
    t += `**第${i === 1 ? "一" : i}条**\n${filler}\n\n`;
  }
  return t;
}

const okFetch = (scoreFn) =>
  jest.fn(async (_url, opts) => {
    const body = JSON.parse(opts.body);
    return {
      ok: true,
      json: async () => ({
        results: body.candidates
          .map((c) => ({ id: c.id, text: c.text, score: scoreFn(c) }))
          .sort((a, b) => b.score - a.score),
      }),
    };
  });

describe("selectAttachmentContext", () => {
  let warn;
  beforeEach(() => {
    rerankerClient._resetWarmState();
    warn = jest.spyOn(console, "warn").mockImplementation(() => {});
    jest.spyOn(console, "log").mockImplementation(() => {});
  });
  afterEach(() => {
    jest.restoreAllMocks();
    delete global.fetch;
  });

  test("Tier 1 returns whole text", async () => {
    global.fetch = jest.fn();
    const r = await selectAttachmentContext({
      files: [{ name: "a.txt", content: "短い文書です。" }],
      query: "q",
      window: 5600,
      fixedTokens: 500,
    });
    expect(r.contextTexts).toEqual(["短い文書です。"]);
    expect(r.notices).toEqual([]);
    expect(global.fetch).not.toHaveBeenCalled();
  });

  test("Tier 2 reranks with `candidates`, fits budget, document order", async () => {
    global.fetch = okFetch((c) => (c.text.includes("第一条") ? 5 : -3));
    const files = [{ name: "law.pdf", content: lawText() }];
    const r = await selectAttachmentContext({
      files,
      query: "第一条の内容は",
      window: 5600,
      fixedTokens: 1000,
    });
    const body = JSON.parse(global.fetch.mock.calls[0][1].body);
    expect(body.candidates).toBeDefined();
    expect(body.documents).toBeUndefined();
    expect(body.candidates.length).toBeLessThanOrEqual(30);
    const joined = r.contextTexts.join("\n\n");
    expect(joined).toContain("第一条");
    expect(joined).toMatch(/【law\.pdf \d+ページ】/);
    expect(countTokens(joined)).toBeLessThanOrEqual(3700);
    const pages = [...joined.matchAll(/【law\.pdf (\d+)ページ】/g)].map((m) =>
      Number(m[1])
    );
    expect([...pages].sort((a, b) => a - b)).toEqual(pages);
    expect(r.notices).toEqual([]);
  });

  test("rerank failure -> head of document + ATTACHMENT_HEAD_ONLY", async () => {
    global.fetch = jest.fn().mockRejectedValue(new Error("down"));
    const r = await selectAttachmentContext({
      files: [{ name: "law.pdf", content: lawText() }],
      query: "第五条",
      window: 5600,
      fixedTokens: 1000,
    });
    expect(r.notices).toContain(NOTICE.HEAD_ONLY);
    const joined = r.contextTexts.join("\n");
    expect(joined).toContain("前文");
    expect(countTokens(joined)).toBeLessThanOrEqual(3700);
  });

  test("D4: compressor passes through and keeps 第一条", async () => {
    global.fetch = okFetch((c) => (c.text.includes("第一条") ? 5 : -3));
    const text = lawText();
    expect(Buffer.byteLength(text)).toBeGreaterThan(50000);
    const window = 5600;
    const system =
      "あなたはアシスタントです。資料のみに基づいて答えてください。";
    const user = "第一条には何が書かれていますか？";
    const fixedTokens = countTokens(system) + countTokens(user) + 50;
    const { contextTexts } = await selectAttachmentContext({
      files: [{ name: "law.pdf", content: text }],
      query: user,
      window,
      fixedTokens,
    });
    const messages = [
      {
        role: "system",
        content: `${system}\nContext:\n${contextTexts.join("\n\n")}`,
      },
      { role: "user", content: user },
    ];
    const llm = {
      model: "gpt-3.5-turbo",
      promptWindowLimit: () => window,
      limits: {
        history: window * 0.15,
        system: window * 0.7,
        user: window * 0.7,
      },
    };
    const input = JSON.parse(JSON.stringify(messages));
    const out = await messageArrayCompressor(llm, messages, []);
    expect(out).toEqual(input);
    expect(JSON.stringify(out)).not.toContain("prompt truncated for brevity");
    expect(out[0].content).toContain("第一条");
  });

  test("literal 'Context:' in attachment survives", async () => {
    global.fetch = okFetch(() => 1);
    const content = "Context: 重要\n" + lawText(60);
    const r = await selectAttachmentContext({
      files: [{ name: "x.txt", content }],
      query: "Context: 重要",
      window: 5600,
      fixedTokens: 1000,
    });
    expect(r.contextTexts.join("\n")).toContain("Context: 重要");
  });

  test("vectorSearch pool used for large docs; absent falls to lexical", async () => {
    global.fetch = okFetch((c) => (c.text.includes("第一条") ? 5 : -3));
    const content = lawText();
    const vectorSearch = jest.fn(async ({ chunks }) => chunks.slice(0, 3));
    const cfg = {
      ...require("../../../utils/attachmentContext/config").FALLBACKS,
      temp_embed_min_pages: 2,
    };
    await selectAttachmentContext({
      files: [{ name: "law.pdf", content }],
      query: "第一条",
      window: 5600,
      fixedTokens: 1000,
      vectorSearch,
      cfg,
    });
    expect(vectorSearch).toHaveBeenCalled();
    const sent = JSON.parse(global.fetch.mock.calls[0][1].body).candidates;
    expect(sent).toHaveLength(3);
    global.fetch.mockClear();
    await selectAttachmentContext({
      files: [{ name: "law.pdf", content }],
      query: "第一条",
      window: 5600,
      fixedTokens: 1000,
      vectorSearch: null,
      cfg,
    });
    expect(
      JSON.parse(global.fetch.mock.calls[0][1].body).candidates.length
    ).toBeGreaterThan(3);
    expect(warn).toBeDefined();
  });
});
