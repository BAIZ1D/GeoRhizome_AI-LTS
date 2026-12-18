const fs = require("fs");
const { computeBudget } = require("../../../utils/attachmentContext/budget");
const {
  loadAttachmentConfig,
  FALLBACKS,
} = require("../../../utils/attachmentContext/config");
const {
  chunkFile,
  pageCount,
} = require("../../../utils/attachmentContext/chunker");
const { rankByBigram } = require("../../../utils/attachmentContext/lexical");

describe("computeBudget", () => {
  test("window - fixed - 600 - safety", () => {
    expect(
      computeBudget({
        window: 5600,
        fixedTokens: 1000,
        cfg: { safety_tokens: 300 },
      })
    ).toBe(3700);
  });
  test("never negative", () => {
    expect(computeBudget({ window: 1000, fixedTokens: 5000, cfg: {} })).toBe(0);
  });
});

describe("loadAttachmentConfig", () => {
  afterEach(() => jest.restoreAllMocks());
  test("fallbacks when file absent", () => {
    jest.spyOn(fs, "existsSync").mockReturnValue(false);
    expect(loadAttachmentConfig()).toEqual({ ...FALLBACKS });
  });
  test("file values override fallbacks", () => {
    jest.spyOn(fs, "existsSync").mockReturnValue(true);
    jest
      .spyOn(fs, "readFileSync")
      .mockReturnValue(JSON.stringify({ attachments: { chunk_chars: 321 } }));
    const cfg = loadAttachmentConfig();
    expect(cfg.chunk_chars).toBe(321);
    expect(cfg.safety_tokens).toBe(FALLBACKS.safety_tokens);
  });
  test("real app_config.json has the block", () => {
    expect(loadAttachmentConfig().chunk_chars).toBe(500);
  });
});

describe("chunkFile", () => {
  test("pages split on markers and article stays in one chunk", async () => {
    const art = "**第一条**\n" + "この法律は目的を定める。".repeat(10);
    const text = `<!-- Page 1 -->\n${art}\n\n<!-- Page 2 -->\n${"第二条 本文。".repeat(20)}`;
    expect(pageCount(text)).toBe(2);
    const chunks = await chunkFile({ file: "a.pdf", text });
    expect(chunks.some((c) => c.page === 2)).toBe(true);
    const first = chunks.find((c) => c.text.includes("**第一条**"));
    expect(first.page).toBe(1);
    expect(first.text).toContain("目的を定める");
    expect(first.id).toBe(`a.pdf#1#${first.offset}`);
    expect(chunks.every((c) => !c.text.includes("<!--"))).toBe(true);
  });
  test("plain text is one page; cap respected", async () => {
    const text = "あ。\n".repeat(2000);
    expect(pageCount(text)).toBe(0);
    const chunks = await chunkFile({ file: "t.txt", text, maxChunks: 5 });
    expect(chunks).toHaveLength(5);
    expect(new Set(chunks.map((c) => c.page))).toEqual(new Set([1]));
  });
});

describe("rankByBigram", () => {
  const chunks = [
    { id: "a", text: "天気の話" },
    { id: "b", text: "第一条 目的について" },
    { id: "c", text: "無関係" },
    { id: "d", text: "無関係2" },
  ];
  test("ranks by overlap, stable ties", () => {
    const r = rankByBigram("第一条の目的", chunks, 3);
    expect(r[0].id).toBe("b");
    expect(r.map((c) => c.id).slice(1)).toEqual(["a", "c"]);
  });
});
