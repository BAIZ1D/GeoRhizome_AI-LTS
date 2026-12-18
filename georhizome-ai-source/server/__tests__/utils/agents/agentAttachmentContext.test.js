const {
  buildAgentDocumentContext,
} = require("../../../utils/attachmentContext/agentContext");

describe("buildAgentDocumentContext", () => {
  it("does not return full content for an over-budget file; passes query and reserve", async () => {
    const big = "あ".repeat(50000);
    const selector = jest.fn(async () => ({
      contextTexts: ["【law.pdf 1ページ】\n第五条"],
      sources: [{ title: "law.pdf" }],
      notices: [],
    }));
    const out = await buildAgentDocumentContext({
      parsedFiles: [{ title: "law.pdf", pageContent: big }],
      pinnedDocs: [{ title: "pin", pageContent: "PINNED WHOLE" }],
      query: "第五条は？",
      window: 5600,
      selector,
      cfg: { enabled: true },
    });
    expect(selector).toHaveBeenCalledTimes(1);
    expect(selector.mock.calls[0][0]).toMatchObject({
      query: "第五条は？",
      window: 5600,
      fixedTokens: 1400,
    });
    expect(out).not.toContain(big);
    expect(out).toContain('<document name="law.pdf">');
    expect(out).toContain("第五条");
    expect(out).toContain("PINNED WHOLE");
  });

  it("returns empty string with no documents", async () => {
    expect(await buildAgentDocumentContext({ window: 5600 })).toBe("");
  });
});
