const fs = require("fs");
const os = require("os");
const path = require("path");
const { createGithubClient } = require("../../../utils/knowledgeSync/github");

const cfg =
  require("../../../utils/knowledgeSync/config").getKnowledgeSyncConfig();

const envelope = (msg) =>
  JSON.stringify({
    message: "Validation Failed",
    errors: [
      { resource: "Release", code: "custom", field: "tag_name", message: msg },
    ],
  });
const RESERVED = "tag_name was used by an immutable release";
const RESTRICTED = "Cannot create ref due to creations being restricted";
const json = (status, body) =>
  new Response(typeof body === "string" ? body : JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });

let tmpFile;
let warn;
beforeAll(() => {
  tmpFile = path.join(os.tmpdir(), `ks-res-${process.pid}.bin`);
  fs.writeFileSync(tmpFile, "x");
});
afterAll(() => fs.rmSync(tmpFile, { force: true }));
beforeEach(() => {
  warn = jest.spyOn(console, "warn").mockImplementation(() => {});
});
afterEach(() => warn.mockRestore());

// Routes by method+URL; `onPatch(tag)` / `onPost(tag)` decide responses.
function mockGithub({ onPost, onPatch } = {}) {
  const calls = [];
  const rels = new Map();
  let id = 0;
  const fetchImpl = async (url, init) => {
    const m = init.method || "GET";
    const u = new URL(url);
    calls.push({ m, path: u.pathname });
    if (m === "GET" && /\/releases$/.test(u.pathname)) return json(200, []);
    if (m === "POST" && /\/releases$/.test(u.pathname)) {
      const tag = JSON.parse(init.body).tag_name;
      const r = onPost && onPost(tag);
      if (r) return r;
      const rel = { id: ++id, tag_name: tag, draft: true };
      rels.set(rel.id, rel);
      return json(201, rel);
    }
    if (m === "PATCH") {
      const rel = rels.get(Number(u.pathname.split("/").pop()));
      const r = onPatch && onPatch(rel.tag_name);
      if (r) return r;
      rel.draft = false;
      return json(200, rel);
    }
    if (m === "DELETE") return new Response(null, { status: 204 });
    if (m === "POST" && u.hostname === "uploads.github.com") {
      if (init.body && init.body.cancel) await init.body.cancel();
      return json(201, { id: 1, name: "catalog.bin" });
    }
    return json(500, { message: "unexpected" });
  };
  const client = createGithubClient({
    getToken: async () => "TEST_PAT",
    config: cfg,
    fetchImpl,
    sleep: async () => {},
  });
  return { client, calls };
}

test("reserved 422 on POST releases -> KS_E_TAG_RESERVED", async () => {
  const { client } = mockGithub({
    onPost: () => json(422, envelope(RESERVED)),
  });
  await expect(
    client.createDraftRelease({ tag: "ks-3f43babd-v1" })
  ).rejects.toMatchObject({ code: "KS_E_TAG_RESERVED" });
});

test("creations-restricted 422 on PATCH -> KS_E_TAG_RESERVED", async () => {
  const { client } = mockGithub({
    onPatch: () => json(422, envelope(RESTRICTED)),
  });
  const rel = await client.createDraftRelease({ tag: "ks-x-v1" });
  await expect(client.publishRelease(rel.id)).rejects.toMatchObject({
    code: "KS_E_TAG_RESERVED",
  });
});

test("unrelated 422 stays KS_E_GITHUB", async () => {
  const { client } = mockGithub({
    onPost: () =>
      json(
        422,
        JSON.stringify({
          message: "Validation Failed",
          errors: [{ resource: "ReleaseAsset", code: "already_exists" }],
        })
      ),
  });
  await expect(
    client.createDraftRelease({ tag: "ks-x-v1" })
  ).rejects.toMatchObject({ code: "KS_E_GITHUB" });
});

test("non-2xx logs status + message, never the PAT", async () => {
  const { client } = mockGithub({
    onPost: () => json(403, { message: "Resource not accessible TEST_PAT" }),
  });
  await expect(
    client.createDraftRelease({ tag: "ks-x-v1" })
  ).rejects.toMatchObject({ code: "KS_E_GITHUB" });
  const logged = JSON.stringify(warn.mock.calls);
  expect(logged).toContain("[KnowledgeSync]");
  expect(logged).toContain("403");
  expect(logged).toContain("Resource not accessible");
  expect(logged).not.toContain("TEST_PAT");
});

test("reserved 422 is logged with status and GitHub message", async () => {
  const { client } = mockGithub({
    onPost: () => json(422, envelope(RESERVED)),
  });
  await expect(client.createDraftRelease({ tag: "t" })).rejects.toBeTruthy();
  const logged = JSON.stringify(warn.mock.calls);
  expect(logged).toContain("422");
  expect(logged).toContain(RESERVED);
  expect(logged).not.toContain("TEST_PAT");
});

test("catalog seq bumps past reserved ks-catalog-0001", async () => {
  const { client, calls } = mockGithub({
    onPatch: (tag) =>
      tag === "ks-catalog-0001" ? json(422, envelope(RESERVED)) : null,
  });
  const out = await client.publishCatalogRelease(tmpFile);
  expect(out).toEqual({ tag: "ks-catalog-0002", seq: 2 });
  const dels = calls.filter((c) => c.m === "DELETE").map((c) => c.path);
  expect(dels.some((p) => /\/releases\/1$/.test(p))).toBe(true);
  expect(dels.some((p) => p.endsWith("/tags/ks-catalog-0001"))).toBe(true);
});

test("catalog exhaustion throws after max_bumps+1 attempts", async () => {
  const { client, calls } = mockGithub({
    onPost: () => json(422, envelope(RESERVED)),
  });
  await expect(client.publishCatalogRelease(tmpFile)).rejects.toMatchObject({
    code: "KS_E_TAG_RESERVED",
  });
  const posts = calls.filter(
    (c) => c.m === "POST" && /\/releases$/.test(c.path)
  );
  expect(posts.length).toBe(cfg.tag_reserved_max_bumps + 1);
});
