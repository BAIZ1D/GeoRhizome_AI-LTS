const os = require("os");
const path = require("path");
const fs = require("fs");

process.env.STORAGE_DIR = fs.mkdtempSync(path.join(os.tmpdir(), "ks-resv-"));

const { createHarness, PASS } = require("../../../__mocks__/ksHarness");
const rel = require("../../../utils/knowledgeSync/releases");
const locks = require("../../../utils/knowledgeSync/locks");
const { stagingRoot } = require("../../../utils/knowledgeSync/paths");

let h;
let warn;
beforeEach(() => {
  locks._resetForTests();
  h = createHarness();
  warn = jest.spyOn(console, "warn").mockImplementation(() => {});
});
afterEach(() => warn.mockRestore());

const publish = (slug) =>
  rel.publishWorkspace({
    slug,
    client: h.mem.client,
    deps: h.deps,
    config: h.cfg,
    passphrase: PASS,
    ctx: h.ctx(),
  });

const catalogOf = async () =>
  (
    await rel.readLatestCatalog({
      client: h.mem.client,
      deps: h.deps,
      config: h.cfg,
      passphrase: PASS,
    })
  ).catalog;

const stagingLeftovers = () => {
  const root = stagingRoot({ config: h.cfg });
  const exp = path.join(root, "exports");
  const pubs = fs.existsSync(root)
    ? fs.readdirSync(root).filter((n) => n.startsWith("pub-"))
    : [];
  const archives = fs.existsSync(exp) ? fs.readdirSync(exp) : [];
  return [...pubs, ...archives];
};

test("v1, v2 reserved -> publishes v3; no leftover drafts; catalog maxVersion 3", async () => {
  h.mem.reserved.add("ks-aaaaaaa1-v1");
  h.mem.reserved.add("ks-aaaaaaa1-v2");
  const r = await publish("ws1");
  expect(r).toMatchObject({ versionId: 3, tag: "ks-aaaaaaa1-v3" });
  expect(h.exportCalls.map((c) => c.versionId)).toEqual([1, 2, 3]);
  expect(h.mem.releases.filter((x) => x.draft)).toEqual([]);
  const e = (await catalogOf()).entries[0];
  expect(e).toMatchObject({ latestVersion: 3, maxVersion: 3 });
  expect(stagingLeftovers()).toEqual([]);
});

test("later publish stays monotonic after a bump (next is 4)", async () => {
  h.mem.reserved.add("ks-aaaaaaa1-v1");
  h.mem.reserved.add("ks-aaaaaaa1-v2");
  await publish("ws1");
  const r = await publish("ws1");
  expect(r.versionId).toBe(4);
});

test("every tag reserved -> KS_E_TAG_RESERVED after max_bumps+1 attempts, nothing changed", async () => {
  await publish("ws2"); // seed a catalog
  const before = await catalogOf();
  const publishedBefore = h.mem.releases
    .filter((x) => !x.draft)
    .map((x) => x.tag_name);
  for (let n = 1; n <= 50; n++) h.mem.reserved.add(`ks-aaaaaaa1-v${n}`);
  h.exportCalls.length = 0;
  await expect(publish("ws1")).rejects.toMatchObject({
    code: "KS_E_TAG_RESERVED",
  });
  expect(h.exportCalls.length).toBe(h.cfg.tag_reserved_max_bumps + 1);
  const drafts = h.mem.calls.filter(
    (c) => c[0] === "createDraft" && String(c[1]).startsWith("ks-aaaaaaa1-")
  );
  expect(drafts.length).toBe(h.cfg.tag_reserved_max_bumps + 1);
  expect(await catalogOf()).toEqual(before);
  expect(h.mem.releases.filter((x) => !x.draft).map((x) => x.tag_name)).toEqual(
    publishedBefore
  );
  expect(stagingLeftovers()).toEqual([]);
  expect(locks.heldCount()).toBe(0);
});

test("reserved catalog seq ks-catalog-0001 is skipped", async () => {
  h.mem.reserved.add("ks-catalog-0001");
  const r = await publish("ws1");
  expect(r.versionId).toBe(1);
  const tags = h.mem.releases
    .filter((x) => x.tag_name.startsWith("ks-catalog-") && !x.draft)
    .map((x) => x.tag_name);
  expect(tags).toEqual(["ks-catalog-0002"]);
});
