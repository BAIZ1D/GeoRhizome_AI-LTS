/* eslint-env jest */
const { TextSplitter } = require("../../../utils/TextSplitter");
const { stripHeader } = require("../../../utils/sparse/rebuild");

const DOC = Array.from(
  { length: 40 },
  (_, i) => `段落${i}: これはテスト文書です。Sentence number ${i}.`
).join("\n\n");

async function run(config) {
  const sp = new TextSplitter({ chunkSize: 120, chunkOverlap: 10, ...config });
  return sp.splitTextWithBodies(DOC);
}

function check({ pageContents, bodies }) {
  expect(pageContents.length).toBeGreaterThan(1);
  expect(pageContents).toHaveLength(bodies.length);
  pageContents.forEach((pc, i) => {
    expect(pc.endsWith(bodies[i])).toBe(true);
    expect(stripHeader(pc)).toBe(bodies[i]);
  });
}

test("stripHeader equals upload bodies with header metadata", async () => {
  check(await run({ chunkHeaderMeta: { title: "T", published: "2024" } }));
});

test("stripHeader equals bodies with embedder prefix + header", async () => {
  check(
    await run({
      chunkPrefix: "search_document: ",
      chunkHeaderMeta: { title: "T" },
    })
  );
});

test("stripHeader is identity without header; non-string -> ''", async () => {
  check(await run({}));
  expect(stripHeader("plain")).toBe("plain");
  expect(stripHeader(null)).toBe("");
  expect(stripHeader(5)).toBe("");
});
