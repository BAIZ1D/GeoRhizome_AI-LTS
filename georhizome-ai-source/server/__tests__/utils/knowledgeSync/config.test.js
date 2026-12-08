const fs = require("fs");
const os = require("os");
const path = require("path");
const {
  getKnowledgeSyncConfig,
  getPatPrefixes,
  DEFAULTS,
} = require("../../../utils/knowledgeSync/config");

const dir = fs.mkdtempSync(path.join(os.tmpdir(), "ks-cfg-"));
const write = (name, content) => {
  const p = path.join(dir, name);
  fs.writeFileSync(
    p,
    typeof content === "string" ? content : JSON.stringify(content)
  );
  return p;
};
afterAll(() => fs.rmSync(dir, { recursive: true, force: true }));

test("full block loaded", () => {
  const p = write("a.json", {
    knowledge_sync: {
      ...DEFAULTS,
      repo: "x/y",
      part_size_bytes: 5,
      scrypt: { N: 1024, r: 8, p: 1, maxmem_bytes: 99, salt_bytes: 16 },
    },
  });
  const c = getKnowledgeSyncConfig({ configPath: p });
  expect(c.repo).toBe("x/y");
  expect(c.part_size_bytes).toBe(5);
  expect(c.scrypt.N).toBe(1024);
  expect(c.allowedScryptParams[0]).toEqual({ N: 1024, r: 8, p: 1 });
});
test("missing block -> defaults", () => {
  const c = getKnowledgeSyncConfig({
    configPath: write("b.json", { other: 1 }),
  });
  expect(c.repo).toBe(DEFAULTS.repo);
  expect(c.scrypt).toEqual(DEFAULTS.scrypt);
});
test("invalid field falls back, others kept", () => {
  const c = getKnowledgeSyncConfig({
    configPath: write("c.json", {
      knowledge_sync: {
        chunk_size_bytes: -1,
        repo: "a/b",
        scrypt: { N: "big" },
      },
    }),
  });
  expect(c.chunk_size_bytes).toBe(DEFAULTS.chunk_size_bytes);
  expect(c.repo).toBe("a/b");
  expect(c.scrypt.N).toBe(DEFAULTS.scrypt.N);
});
test("bad JSON -> defaults", () => {
  const warn = jest.spyOn(console, "warn").mockImplementation(() => {});
  const c = getKnowledgeSyncConfig({ configPath: write("d.json", "{nope") });
  expect(c.repo).toBe(DEFAULTS.repo);
  warn.mockRestore();
});

test("transport keys: defaults and invalid fallback", () => {
  const c = getKnowledgeSyncConfig({ configPath: write("d.json", {}) });
  expect(c.upload_attempts).toBe(5);
  expect(c.upload_backoff_min_ms).toBe(2000);
  expect(c.upload_backoff_max_ms).toBe(60000);
  expect(c.download_attempts).toBe(5);
  expect(c.github_api_timeout_ms).toBe(60000);
  expect(c.catalog_cache_ttl_ms).toBe(300000);
  expect(c.job_retention_ms).toBe(3600000);
  expect(c.job_poll_interval_ms).toBe(1000);
  expect(c.release_list_per_page).toBe(100);
  expect(c.max_redirect_hops).toBe(5);
  expect(c.catalog_max_probe).toBe(20);
  expect(c.catalog_tag_prefix).toBe("ks-catalog-");
  const b = getKnowledgeSyncConfig({
    configPath: write("e.json", {
      knowledge_sync: {
        upload_attempts: 0,
        catalog_max_probe: "x",
        catalog_tag_prefix: " ",
        job_poll_interval_ms: 250,
      },
    }),
  });
  expect(b.upload_attempts).toBe(5);
  expect(b.catalog_max_probe).toBe(20);
  expect(b.catalog_tag_prefix).toBe("ks-catalog-");
  expect(b.job_poll_interval_ms).toBe(250);
});

test("import_batch_size default, override, invalid fallback", () => {
  const d = getKnowledgeSyncConfig({ configPath: write("d1.json", {}) });
  expect(d.import_batch_size).toBe(500);
  const o = getKnowledgeSyncConfig({
    configPath: write("d2.json", { knowledge_sync: { import_batch_size: 50 } }),
  });
  expect(o.import_batch_size).toBe(50);
  for (const bad of [0, -3, 1.5, "9"]) {
    const x = getKnowledgeSyncConfig({
      configPath: write("d3.json", {
        knowledge_sync: { import_batch_size: bad },
      }),
    });
    expect(x.import_batch_size).toBe(500);
  }
});

test("pat_prefixes: default ghp_/github_pat_, override, invalid fallback", () => {
  const d = getPatPrefixes({ configPath: write("p1.json", {}) });
  expect(d).toEqual(["ghp_", "github_pat_"]);
  expect(
    JSON.stringify(getKnowledgeSyncConfig({ configPath: write("p0.json", {}) }))
  ).not.toMatch(/ghp_|github_pat_/);
  expect(DEFAULTS.pat_prefixes).toEqual(["ghp_", "github_pat_"]);
  const o = getPatPrefixes({
    configPath: write("p2.json", {
      knowledge_sync: { pat_prefixes: ["ghp_", "github_pat_", "ghs_"] },
    }),
  });
  expect(o).toEqual(["ghp_", "github_pat_", "ghs_"]);
  for (const bad of [[], "ghs_", [""], ["ghs"], ["g h_"], [1], ["x".repeat(20)]]) {
    const x = getPatPrefixes({
      configPath: write("p3.json", { knowledge_sync: { pat_prefixes: bad } }),
    });
    expect(x).toEqual(["ghp_", "github_pat_"]);
  }
});
