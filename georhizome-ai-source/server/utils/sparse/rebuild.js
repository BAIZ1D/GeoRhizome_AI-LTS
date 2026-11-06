/**
 * Sparse backfill engine (Phase 13, UX-01).
 *
 * Encodes only rows whose `sparse_idx IS NULL` from header-stripped stored
 * chunk text and writes them back with a full-row mergeInsert on `id`. Never
 * re-embeds, never reads source files, never touches dense vectors. A rerun
 * after interruption naturally resumes (NULL rows are the cursor). Poison
 * rows FAIL the job with an error code (no skip, no truncation).
 *
 * Runs under the workspace "embed" lock (ref-counted) so uploads keep working
 * while import/rollback get KS_E_BUSY. Version growth: one mergeInsert version
 * per page; optimize/cleanup is deliberately deferred (not called here).
 * Header stripping mirrors TextSplitter.stringifyHeader.
 */
const fs = require("fs");
const path = require("path");
const { v4: uuidv4 } = require("uuid");
const lancedb = require("@lancedb/lancedb");
const locks = require("../knowledgeSync/locks");
const { encodeSparse, loadSparseConfig } = require("./client");
const { bulkEncodeConfig } = require("./config");
const { SparseError } = require("./errors");
const { recordSparseBuild } = require("./recordBuild");
const { buildTypedTable, ensureSparseColumns } = require("./schema");

const OPEN = "<document_metadata>\n";
const CLOSE = "</document_metadata>\n\n";
const MAX_RETRIES = 3;
const MAX_LOCATIONS = 20;

const jobs = new Map(); // slug -> latest job
const active = new Map(); // slug -> running job

/** Remove the upload-time chunk header (and any embedder prefix before it). */
function stripHeader(text) {
  if (typeof text !== "string") return "";
  const start = text.indexOf(OPEN);
  if (start === -1) return text;
  const end = text.indexOf(CLOSE, start + OPEN.length);
  if (end === -1) return text;
  return text.slice(end + CLOSE.length);
}

const markerPath = (uri, slug) =>
  path.join(uri, `${slug}__sparse_rebuild.json`);

const GONE_RE = /not found|does not exist|TableNotFound|no such table/i;

function toPlain(v) {
  if (v === null || v === undefined) return v ?? null;
  if (typeof v === "bigint") return Number(v);
  if (Array.isArray(v) || v instanceof Date) return v;
  if (ArrayBuffer.isView(v)) return Array.from(v);
  if (typeof v === "object") {
    if (typeof v.toJSON === "function") {
      return v.toJSON();
    }
    if (typeof v.toArray === "function") return Array.from(v.toArray());
  }
  return v;
}

function plainRow(r, sparse) {
  const out = {};
  for (const k of Object.keys(r)) out[k] = toPlain(r[k]);
  out.vector = Array.from(r.vector);
  out.sparse_idx = sparse.indices;
  out.sparse_val = sparse.values;
  return out;
}

function location(r) {
  const f = r.source_filename;
  const p = r.page_reference;
  return `${f ?? "unknown"}${p != null ? `#${p}` : ""}`;
}

/**
 * Count NULL-sparse rows whose stripped body exceeds max_input_chars.
 * @returns {Promise<{count:number, locations:string[]}>}
 */
async function countOversized(table, cfg = loadSparseConfig()) {
  const names = new Set((await table.schema()).fields.map((f) => f.name));
  const cols = ["id", "text"].concat(
    ["source_filename", "page_reference"].filter((c) => names.has(c))
  );
  const filter = names.has("sparse_idx") ? "sparse_idx IS NULL" : null;
  const n = await table.countRows(filter || undefined);
  if (n === 0) return { count: 0, locations: [] };
  let q = table.query();
  if (filter) q = q.where(filter);
  const rows = await q.select(cols).limit(n).toArray();
  let count = 0;
  const locs = new Set();
  for (const r of rows) {
    if ([...stripHeader(r.text)].length > cfg.max_input_chars) {
      count += 1;
      if (locs.size < MAX_LOCATIONS) locs.add(location(r));
    }
  }
  return { count, locations: [...locs] };
}

async function mergeWithRetry(table, rows) {
  let lastErr;
  for (let i = 0; i < MAX_RETRIES; i += 1) {
    try {
      await table
        .mergeInsert("id")
        .whenMatchedUpdateAll()
        .execute(buildTypedTable(rows));
      return;
    } catch (e) {
      lastErr = e;
      if (!/conflict|retry/i.test(String(e?.message))) throw e;
      await table.checkoutLatest();
    }
  }
  throw lastErr;
}

function fail(job, code) {
  job.state = "failed";
  job.errorCode = code;
}

async function runLoop(job, { uri, encode, cfg }) {
  const slug = job.slug;
  const marker = markerPath(uri, slug);
  try {
    let table;
    try {
      const client = await lancedb.connect(uri);
      table = await ensureSparseColumns(client, slug);
    } catch (e) {
      return fail(
        job,
        GONE_RE.test(String(e?.message))
          ? "REBUILD_E_NAMESPACE_GONE"
          : "REBUILD_E_UNKNOWN"
      );
    }
    fs.mkdirSync(uri, { recursive: true });
    fs.writeFileSync(
      marker,
      JSON.stringify({ slug, jobId: job.id, startedAt: job.startedAt })
    );

    const over = await countOversized(table, cfg);
    job.oversized = over.count;
    if (over.count > 0) {
      job.detail = { locations: over.locations };
      return fail(job, "SPARSE_E_TOO_LARGE");
    }

    const encCfg = bulkEncodeConfig(cfg);
    const metas = [];
    let encoded = false;
    let hadSparseBefore = null;

    for (;;) {
      await table.checkoutLatest();
      const total = await table.countRows();
      const withSparse = await table.countRows("sparse_idx IS NOT NULL");
      const nullBefore = await table.countRows("sparse_idx IS NULL");
      job.total = total;
      job.current = withSparse;
      if (hadSparseBefore === null) hadSparseBefore = withSparse > 0;
      if (nullBefore === 0) break;

      const page = await table
        .query()
        .where("sparse_idx IS NULL")
        .limit(cfg.rebuild_page_size)
        .toArray();
      if (page.length === 0) break;

      encoded = true;
      const sparse = await encode(
        page.map((r) => stripHeader(r.text)),
        {
          cfg: encCfg,
          onMeta: (m) => metas.push(m),
          onProgress: (done) => {
            job.current = withSparse + done;
          },
        }
      );
      await mergeWithRetry(
        table,
        page.map((r, i) => plainRow(r, sparse[i]))
      );

      await table.checkoutLatest();
      const nullAfter = await table.countRows("sparse_idx IS NULL");
      if (nullAfter >= nullBefore) return fail(job, "REBUILD_E_NO_PROGRESS");
    }
    // D-01..D-03: record provenance only on a clean finish and only if this
    // run encoded something; written before the embed lock is released.
    if (encoded) {
      await recordSparseBuild(slug, metas, {
        hadSparseBefore: hadSparseBefore === true,
      });
    }
    job.current = job.total;
    job.state = "completed";
  } catch (e) {
    if (e instanceof SparseError) fail(job, e.code);
    else if (GONE_RE.test(String(e?.message))) {
      fail(job, "REBUILD_E_NAMESPACE_GONE");
    } else {
      console.warn(`[SparseRebuild] ${slug} failed: ${e?.name}`);
      fail(job, "REBUILD_E_UNKNOWN");
    }
  } finally {
    try {
      fs.rmSync(marker, { force: true });
    } catch {
      /* ignore */
    }
    job.finishedAt = Date.now();
    active.delete(slug);
    locks.release(slug, "embed");
  }
}

/**
 * Start (or re-attach to) the rebuild for a workspace. Synchronous up to the
 * lock so KS_E_BUSY throws (route -> 409); the loop runs in the background.
 */
function startRebuild(slug, opts = {}) {
  const running = active.get(slug);
  if (running) return running;
  const uri = opts.uri;
  const encode = opts.encode || encodeSparse;
  const cfg = opts.cfg || loadSparseConfig();
  const id = uuidv4();
  locks.acquire(slug, "embed", id);
  const job = {
    id,
    slug,
    state: "running",
    stage: "sparse",
    current: 0,
    total: 0,
    errorCode: null,
    oversized: 0,
    detail: null,
    startedAt: Date.now(),
    finishedAt: null,
  };
  jobs.set(slug, job);
  active.set(slug, job);
  runLoop(job, { uri, encode, cfg }).catch(() => {});
  return job;
}

function getJob(slug, { uri } = {}) {
  const j = jobs.get(slug);
  if (j) return j;
  if (uri && fs.existsSync(markerPath(uri, slug))) {
    return { slug, state: "interrupted", stage: "sparse", errorCode: null };
  }
  return { slug, state: "idle" };
}

function _resetForTests() {
  jobs.clear();
  active.clear();
}

module.exports = {
  stripHeader,
  startRebuild,
  getJob,
  countOversized,
  _resetForTests,
};
