const fs = require("fs");
const os = require("os");
const path = require("path");
const crypto = require("crypto");
const { v4: uuidv4 } = require("uuid");

process.env.STORAGE_DIR =
  process.env.STORAGE_DIR || path.join(os.tmpdir(), "ks-rb-init");

jest.mock("../../../models/workspace", () => ({
  Workspace: {
    get: jest.fn(async ({ slug }) => (slug === "loc" ? { id: 1, slug } : null)),
  },
}));
jest.mock(
  "../../../utils/prisma",
  () => require("../../../__testhelpers__/memdb").db
);

const lancedb = require("@lancedb/lancedb");
const memdb = require("../../../__testhelpers__/memdb");
const { rollbackWorkspace } = require("../../../utils/knowledgeSync/rollback");
const {
  recoverKnowledgeSync,
} = require("../../../utils/knowledgeSync/recovery");
const swap = require("../../../utils/knowledgeSync/swap");
const journalLib = require("../../../utils/knowledgeSync/journal");
const marker = require("../../../utils/knowledgeSync/marker");
const sparseBuild = require("../../../utils/knowledgeSync/sparseBuild");
const {
  computeSparseDigest,
} = require("../../../utils/knowledgeSync/sparseIntegrity");
const {
  buildTypedTable,
  hasSparseColumns,
} = require("../../../utils/sparse/schema");
const locks = require("../../../utils/knowledgeSync/locks");
const paths = require("../../../utils/knowledgeSync/paths");
const { KnowledgeSyncError } = require("../../../utils/knowledgeSync/errors");
const {
  getKnowledgeSyncConfig,
} = require("../../../utils/knowledgeSync/config");

const SLUG = "loc";
const OLD_ENV = { ...process.env };
let root;

function hashDir(dir) {
  if (!fs.existsSync(dir)) return null;
  const out = [];
  const walk = (d, rel) => {
    for (const e of fs.readdirSync(d).sort()) {
      const p = path.join(d, e);
      const r = rel ? `${rel}/${e}` : e;
      if (fs.statSync(p).isDirectory()) walk(p, r);
      else
        out.push(
          r +
            ":" +
            crypto.createHash("sha1").update(fs.readFileSync(p)).digest("hex")
        );
    }
  };
  walk(dir, "");
  return out.join("|");
}
const liveLance = () => paths.lanceTablePath(SLUG);
const liveDocs = () => paths.ksDocsDir(SLUG);
const bk = () => paths.backupRoot(SLUG);
const pend = () => swap._testOnly.pendingRoot(SLUG);
const countRows = async (dir) => {
  const conn = await lancedb.connect(path.dirname(dir));
  return (await conn.openTable(path.basename(dir, ".lance"))).countRows();
};

async function makeLance(dir, name, n, tag) {
  const conn = await lancedb.connect(dir);
  await conn.createTable(
    name,
    Array.from({ length: n }, (_, i) => ({
      id: `${tag}${i}`,
      vector: [0.1, 0.2],
      text: tag,
    }))
  );
}
function seedLive(tag = "old") {
  fs.mkdirSync(liveDocs(), { recursive: true });
  fs.writeFileSync(path.join(liveDocs(), `${tag}.json`), `{"t":"${tag}"}`);
}
async function seedLiveFull() {
  await makeLance(paths.lancedbRoot(), SLUG, 2, "o");
  seedLive("old");
  memdb.state.docs.push({
    id: 1,
    docId: "old1",
    filename: "old.json",
    docpath: "custom-documents/ks-loc/old.json",
    workspaceId: 1,
    metadata: null,
    pinned: false,
    watched: false,
    createdAt: new Date(0),
    lastUpdatedAt: new Date(0),
  });
  memdb.state.nextId = 2;
  memdb.state.vecs.push({ docId: "old1", vectorId: "o0" });
  memdb.state.settings.set(
    marker.markerLabel(SLUG),
    JSON.stringify({ jobId: "x", versionId: 1, sourceRandomId: "r" })
  );
}

async function makeSource(tag, nRows = 3) {
  const jobId = uuidv4();
  const x = path.join(journalLib.jobDir(jobId), "x");
  await makeLance(path.join(x, "lancedb"), "src", nRows, tag);
  fs.mkdirSync(path.join(x, "documents"), { recursive: true });
  fs.writeFileSync(path.join(x, "documents", `${tag}.json`), `{"t":"${tag}"}`);
  return {
    jobId,
    source: {
      lance: path.join(x, "lancedb", "src.lance"),
      docs: path.join(x, "documents"),
      rows: {
        docs: [
          {
            docId: `${tag}1`,
            filename: `${tag}.json`,
            docpath: `custom-documents/ks-loc/${tag}.json`,
            metadata: null,
            pinned: false,
            watched: false,
            createdAt: "2024-01-01T00:00:00.000Z",
          },
        ],
        vectors: [{ docId: `${tag}1`, vectorId: `${tag}0` }],
      },
      marker: { versionId: 2, sourceRandomId: "r", syncedAt: "t" },
    },
  };
}

const run = (jobId, source, kind = "import") =>
  locks.withWorkspaceLock(SLUG, kind, () =>
    swap.runSwap({ jobId, kind, slug: SLUG, workspaceId: 1, source })
  );
const snap = () => ({
  lance: hashDir(liveLance()),
  docs: hashDir(liveDocs()),
  db: memdb.snapshot(),
});

const bkSnap = () => ({
  lance: hashDir(path.join(bk(), "lance")),
  docs: hashDir(path.join(bk(), "docs")),
  rows: fs.existsSync(path.join(bk(), "rows.json"))
    ? fs.readFileSync(path.join(bk(), "rows.json"), "utf-8")
    : null,
});
const readIds = async (dir) => {
  const conn = await lancedb.connect(path.dirname(dir));
  const t = await conn.openTable(path.basename(dir, ".lance"));
  return (await t.query().toArray()).map((r) => r.id).sort();
};

beforeEach(() => {
  root = fs.mkdtempSync(path.join(os.tmpdir(), "ks-rb-"));
  process.env.STORAGE_DIR = root;
  process.env.NODE_ENV = "test";
  locks._resetForTests();
  memdb.reset();
  swap.setFailpoint(null);
  jest.restoreAllMocks();
});
afterEach(() => {
  swap.setFailpoint(null);
  process.env = { ...OLD_ENV };
  fs.rmSync(root, { recursive: true, force: true });
});


const N = 12;
const READY = {
  modelId: "model-A",
  revision: "rev-A",
  vocabSize: 1000,
  state: "ready",
};
const BUILD_LABEL = () => sparseBuild.buildLabel(SLUG);
const tableOf = async (dir) => {
  const conn = await lancedb.connect(path.dirname(dir));
  return conn.openTable(path.basename(dir, ".lance"));
};
const liveHasSparse = async () => hasSparseColumns(await tableOf(liveLance()));
const liveDigest = async () =>
  computeSparseDigest(await tableOf(liveLance()), N);
const readRec = async () => sparseBuild.readBuild(SLUG);

async function seedSparseLive() {
  await seedLiveFull();
  const conn = await lancedb.connect(paths.lancedbRoot());
  await conn.createTable(
    SLUG,
    buildTypedTable(
      Array.from({ length: N }, (_, i) => ({
        id: `o${i}`,
        vector: [0.1, 0.2],
        text: "o",
        sparse_idx: [1, 2, 3 + i],
        sparse_val: [0.5, 0.25, 0.125],
      }))
    ),
    { mode: "overwrite" }
  );
  memdb.state.settings.set(BUILD_LABEL(), JSON.stringify(READY));
}

test("rollback restores dense+sparse and the prior record; import does not mutate backup", async () => {
  await seedSparseLive();
  expect(await liveHasSparse()).toBe(true);
  const digestBefore = await liveDigest();
  const a = await makeSource("two", 3);
  await run(a.jobId, { ...a.source, sparseBuild: null });
  expect(await liveHasSparse()).toBe(false);
  expect(await readRec()).toBeNull();
  const bkAfterImport = bkSnap();
  expect(bkAfterImport.lance).not.toBeNull();
  // a second read of the backup shows it is stable (not mutated afterwards)
  expect(bkSnap()).toEqual(bkAfterImport);

  await rollbackWorkspace({ slug: SLUG, userId: 1 });
  expect(await liveHasSparse()).toBe(true);
  expect(await liveDigest()).toBe(digestBefore);
  expect(await readRec()).toMatchObject({
    modelId: "model-A",
    revision: "rev-A",
    vocabSize: 1000,
    state: "ready",
  });
});

test("legacy backup without sparse_build.json restores as no record, columns kept", async () => {
  await seedSparseLive();
  const a = await makeSource("two", 3);
  await run(a.jobId, { ...a.source, sparseBuild: null });
  fs.rmSync(path.join(bk(), "sparse_build.json"), { force: true });
  memdb.state.settings.set(BUILD_LABEL(), JSON.stringify(READY));
  await rollbackWorkspace({ slug: SLUG, userId: 1 });
  expect(await readRec()).toBeNull();
  expect(await liveHasSparse()).toBe(true);
});

test("forged backup record never restores as ready", async () => {
  await seedSparseLive();
  const a = await makeSource("two", 3);
  await run(a.jobId, { ...a.source, sparseBuild: null });
  fs.writeFileSync(
    path.join(bk(), "sparse_build.json"),
    JSON.stringify({ state: "ready" })
  );
  await rollbackWorkspace({ slug: SLUG, userId: 1 });
  expect((await readRec()).state).toBe("unknown");
});

test("import with ready record sets it; null clears a previous record", async () => {
  await seedLiveFull();
  expect(await readRec()).toBeNull();
  const a = await makeSource("two", 3);
  await run(a.jobId, { ...a.source, sparseBuild: READY });
  expect(await readRec()).toMatchObject(READY);
  const b = await makeSource("three", 3);
  await run(b.jobId, { ...b.source, sparseBuild: null });
  expect(await readRec()).toBeNull();
  expect(memdb.state.settings.has(BUILD_LABEL())).toBe(false);
});
