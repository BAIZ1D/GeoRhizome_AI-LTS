#!/usr/bin/env node
// Phase 19: Knowledge Sync round trip against REAL GitHub releases, through the running
// georhizome-core container API. CI only (docker-core-verify); never run on the dev Mac.
//
// Isolation: the caller writes CI-only knowledge_sync overrides (catalog_tag_prefix,
// catalog_release_tag, pat_prefixes += ghs_) into the INSTALLED config copy mounted at
// /config; this script refuses to publish unless that config carries this run's unique
// prefix. Every release the run creates is deleted (release + tag) in `finally`, and the
// set of releases the run does not own must be byte-identical before and after.
//
// Token: GITHUB_TOKEN from env; never printed, never written to the result JSON.
import { readFileSync, writeFileSync, existsSync } from "node:fs";
import { basename } from "node:path";
import { streamChat, answerText } from "./e2e_lib.mjs";
import {
  ciNames,
  selectCiReleases,
  prodSnapshot,
  docTitles,
  sourceTitles,
  compareRoundtrip,
} from "./ks_roundtrip_lib.mjs";

const USAGE = `Usage: node scripts/ci/knowledge_sync_roundtrip.mjs [options]
  --base <url>        Server base URL (default http://127.0.0.1:3001)
  --config <json>     Installed app_config.json mounted at /config (required)
  --fixture <pdf>     Fixture (default scripts/ci/fixtures/ja_scan.pdf)
  --manifest <json>   Fixture manifest (default scripts/ci/fixtures/ja_scan.json)
  --out <json>        Result JSON (default ks-roundtrip.json)
  --state <json>      Run state for --cleanup-only (default ks-roundtrip.state.json)
  --cleanup-only      Delete this run's CI releases/tags and exit
Env: GITHUB_TOKEN, GITHUB_REPOSITORY, GITHUB_RUN_ID, GITHUB_RUN_ATTEMPT, GITHUB_SHA`;

const argv = process.argv.slice(2);
if (argv.includes("-h") || argv.includes("--help")) {
  console.log(USAGE);
  process.exit(0);
}
const opt = {
  base: "http://127.0.0.1:3001",
  config: null,
  fixture: "scripts/ci/fixtures/ja_scan.pdf",
  manifest: "scripts/ci/fixtures/ja_scan.json",
  out: "ks-roundtrip.json",
  state: "ks-roundtrip.state.json",
  cleanupOnly: false,
};
for (let i = 0; i < argv.length; i++) {
  const a = argv[i];
  const v = () => argv[++i];
  if (a === "--base") opt.base = v();
  else if (a === "--config") opt.config = v();
  else if (a === "--fixture") opt.fixture = v();
  else if (a === "--manifest") opt.manifest = v();
  else if (a === "--out") opt.out = v();
  else if (a === "--state") opt.state = v();
  else if (a === "--cleanup-only") opt.cleanupOnly = true;
}

const TOKEN = process.env.GITHUB_TOKEN || "";
const REPO = process.env.GITHUB_REPOSITORY || "";
if (!TOKEN || !/^[\w.-]+\/[\w.-]+$/.test(REPO)) {
  console.error("GITHUB_TOKEN and GITHUB_REPOSITORY are required");
  process.exit(2);
}
const names = ciNames({
  runId: process.env.GITHUB_RUN_ID,
  attempt: process.env.GITHUB_RUN_ATTEMPT || "1",
});
const scrub = (s) => String(s ?? "").split(TOKEN).join("[REDACTED]");
const log = (m) => console.log(`[ks-rt] ${scrub(m)}`);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// ---------- GitHub REST (token only for api.github.com) ----------
async function gh(method, path, body, okStatuses = []) {
  const res = await fetch(`https://api.github.com${path}`, {
    method,
    headers: {
      Authorization: `Bearer ${TOKEN}`,
      Accept: "application/vnd.github+json",
      "X-GitHub-Api-Version": "2022-11-28",
      ...(body ? { "Content-Type": "application/json" } : {}),
    },
    body: body ? JSON.stringify(body) : undefined,
    signal: AbortSignal.timeout(60_000),
  });
  const text = await res.text();
  if (!res.ok && !okStatuses.includes(res.status))
    throw new Error(`GitHub ${method} ${path} -> ${res.status} ${scrub(text).slice(0, 300)}`);
  let data = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = null;
  }
  return { status: res.status, data };
}
async function listReleases() {
  const out = [];
  for (let page = 1; page <= 50; page++) {
    const { data } = await gh("GET", `/repos/${REPO}/releases?per_page=100&page=${page}`);
    out.push(...data);
    if (data.length < 100) break;
  }
  return out;
}
const tagRefs = async (prefix) =>
  (await gh("GET", `/repos/${REPO}/git/matching-refs/tags/${encodeURIComponent(prefix)}`)).data
    .map((r) => r.ref.replace(/^refs\/tags\//, ""));
const deleteTag = (tag) =>
  gh("DELETE", `/repos/${REPO}/git/refs/tags/${encodeURIComponent(tag)}`, null, [404, 422]);

// ---------- app API ----------
async function api(method, path, body, { timeoutMs = 120_000, okStatuses = [] } = {}) {
  const res = await fetch(`${opt.base}/api${path}`, {
    method,
    headers: body ? { "Content-Type": "application/json" } : {},
    body: body ? JSON.stringify(body) : undefined,
    signal: AbortSignal.timeout(timeoutMs),
  });
  const text = await res.text();
  let data = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = text;
  }
  if (!res.ok && !okStatuses.includes(res.status))
    throw new Error(`${method} ${path} -> HTTP ${res.status} ${scrub(JSON.stringify(data)).slice(0, 400)}`);
  return { status: res.status, data };
}

async function runJob(path, body = {}) {
  const { data } = await api("POST", path, body);
  const id = data?.jobId;
  if (!id) throw new Error(`${path}: no jobId`);
  const end = Date.now() + 45 * 60_000;
  let last = "";
  while (Date.now() < end) {
    const { data: j } = await api("GET", `/knowledge-sync/jobs/${id}`);
    const job = j.job;
    const s = `${job.state}/${job.phase}/${job.percent ?? ""}`;
    if (s !== last) log(`${path} job ${s}`);
    last = s;
    if (job.state === "awaiting_confirm")
      await api("POST", `/knowledge-sync/jobs/${id}/confirm`, {});
    else if (job.state === "succeeded") return job;
    else if (["failed", "cancelled", "interrupted"].includes(job.state))
      throw new Error(`${path} job ${job.state}: ${JSON.stringify(job.error)}`);
    await sleep(Math.max(500, j.job_poll_interval_ms || 1000));
  }
  throw new Error(`${path} job did not finish in time`);
}

async function snapshotWorkspace(slug, manifest) {
  const { data } = await api("GET", `/workspace/${slug}`);
  const { data: v } = await api("GET", `/system/system-vectors?slug=${encodeURIComponent(slug)}`);
  // Greedy decoding: identical retrieved context must give the identical answer,
  // so a sampling draw cannot decide the comparison (the grounding gate is unchanged).
  await api("POST", `/workspace/${slug}/update`, { openAiTemp: 0 });
  const { chunks } = await streamChat(opt.base, slug, manifest.question);
  const s = {
    docTitles: docTitles(data?.workspace),
    vectorCount: Number(v?.vectorCount ?? -1),
    chunks,
  };
  log(
    `snapshot ${slug}: docs=${JSON.stringify(s.docTitles)} vectors=${s.vectorCount} sources=${JSON.stringify(sourceTitles(chunks))} answer="${answerText(chunks).slice(0, 120).replace(/\s+/g, " ")}"`
  );
  return s;
}
const brief = (s) => ({
  docTitles: s.docTitles,
  vectorCount: s.vectorCount,
  sources: sourceTitles(s.chunks),
  answer: answerText(s.chunks).slice(0, 1000),
});

async function deleteWorkspace(slug) {
  await api("DELETE", `/workspace/${slug}`);
  const { data } = await api("GET", `/workspace/${slug}`);
  const { data: v } = await api("GET", `/system/system-vectors?slug=${encodeURIComponent(slug)}`);
  if (data?.workspace || Number(v?.vectorCount) !== 0)
    throw new Error(`workspace ${slug} not fully deleted before restore`);
}

// ---------- cleanup ----------
function readState() {
  try {
    return existsSync(opt.state) ? JSON.parse(readFileSync(opt.state, "utf8")) : {};
  } catch {
    return {};
  }
}
async function cleanup(rid) {
  const ctx = { names, rid: rid ?? null };
  const rels = selectCiReleases(await listReleases(), ctx);
  for (const r of rels) {
    await gh("DELETE", `/repos/${REPO}/releases/${r.id}`, null, [404]);
    await deleteTag(r.tag_name);
  }
  const prefixes = [names.catalogPrefix, names.probeTag, ...(rid ? [`ks-${rid}-v`] : [])];
  for (const p of prefixes)
    for (const t of await tagRefs(p))
      if (selectCiReleases([{ tag_name: t }], ctx).length) await deleteTag(t);
  const leftRel = selectCiReleases(await listReleases(), ctx).map((r) => r.tag_name);
  const leftTags = [];
  for (const p of prefixes)
    for (const t of await tagRefs(p))
      if (selectCiReleases([{ tag_name: t }], ctx).length) leftTags.push(t);
  log(`cleanup: deleted ${rels.length} release(s); left releases=${JSON.stringify(leftRel)} tags=${JSON.stringify(leftTags)}`);
  return { deletedReleases: rels.map((r) => r.tag_name), leftReleases: leftRel, leftTags };
}

// Deleting a NON-immutable published release + its tag must free the tag name.
async function probeTagReuse() {
  const sha = process.env.GITHUB_SHA;
  const mk = () =>
    gh("POST", `/repos/${REPO}/releases`, {
      tag_name: names.probeTag,
      target_commitish: sha,
      name: names.probeTag,
      body: "CI probe (phase 19); deleted by the same run.",
      draft: false,
      make_latest: "false",
    }, [422]);
  const first = await mk();
  if (first.status !== 201) throw new Error(`probe create failed ${first.status}`);
  await gh("DELETE", `/repos/${REPO}/releases/${first.data.id}`);
  await deleteTag(names.probeTag);
  const again = await mk();
  const reusable = again.status === 201;
  if (reusable) {
    await gh("DELETE", `/repos/${REPO}/releases/${again.data.id}`);
    await deleteTag(names.probeTag);
  }
  log(`tag-reuse probe: recreate after delete -> ${again.status} (reusable=${reusable})`);
  return { reusable, recreateStatus: again.status, message: reusable ? null : scrub(JSON.stringify(again.data)).slice(0, 300) };
}

async function main() {
  const result = { names, repo: REPO, ok: false, steps: [], reasons: [] };
  const step = async (name, fn) => {
    const t0 = Date.now();
    log(`>> ${name}`);
    try {
      const out = await fn();
      result.steps.push({ name, ok: true, ms: Date.now() - t0 });
      return out;
    } catch (e) {
      result.steps.push({ name, ok: false, ms: Date.now() - t0, error: scrub(e.message) });
      throw e;
    }
  };
  const save = () => writeFileSync(opt.out, scrub(JSON.stringify(result, null, 2)));

  if (opt.cleanupOnly) {
    const st = readState();
    result.cleanup = await cleanup(st.rid);
    result.ok = !result.cleanup.leftReleases.length && !result.cleanup.leftTags.length;
    writeFileSync(opt.out.replace(/\.json$/, ".cleanup.json"), JSON.stringify(result, null, 2));
    process.exit(result.ok ? 0 : 1);
  }

  const manifest = JSON.parse(readFileSync(opt.manifest, "utf8"));
  let rid = null;
  let prodBefore = null;
  writeFileSync(opt.state, JSON.stringify({ names, rid }));
  try {
    await step("isolation: installed config carries this run's CI prefix", () => {
      const ks = JSON.parse(readFileSync(opt.config, "utf8")).knowledge_sync || {};
      if (ks.catalog_tag_prefix !== names.catalogPrefix || ks.catalog_release_tag !== names.catalogReleaseTag)
        throw new Error(`config not isolated: prefix=${ks.catalog_tag_prefix} tag=${ks.catalog_release_tag}`);
      if (ks.repo !== REPO) throw new Error(`config repo ${ks.repo} != ${REPO}`);
    });
    prodBefore = await step("snapshot releases not owned by this run", async () =>
      prodSnapshot(await listReleases(), { names, rid: null })
    );
    result.tagProbe = await step("probe: deleted non-immutable release frees its tag", probeTagReuse);

    {
      // Shape only (never the value): diagnoses KS_E_PAT_INVALID without leaking.
      const m = TOKEN.match(/^([a-z_]+?_)(.*)$/s);
      result.tokenShape = {
        prefix: m ? m[1] : null,
        length: TOKEN.length,
        bodyCharsetOk: m ? /^[A-Za-z0-9_]{20,}$/.test(m[2]) : false,
        otherChars: [...new Set((m ? m[2] : TOKEN).replace(/[A-Za-z0-9_]/g, ""))].join(""),
      };
      log(`token shape ${JSON.stringify(result.tokenShape)}`);
    }
    await step("set PAT via PUT /knowledge-sync/pat", async () => {
      const { data } = await api("PUT", "/knowledge-sync/pat", { pat: TOKEN });
      if (data?.pat?.configured !== true || data.pat.last4 !== TOKEN.slice(-4))
        throw new Error("PAT status not configured");
    });
    await step("set passphrase", async () => {
      const pass = `ci-${names.workspaceName}-${Math.random().toString(36).slice(2)}`;
      const { data } = await api("PUT", "/knowledge-sync/passphrase", { passphrase: pass });
      if (data?.passphrase?.configured !== true) throw new Error("passphrase not configured");
    });

    const slug = await step("create workspace + upload fixture", async () => {
      const { data } = await api("POST", "/workspace/new", { name: names.workspaceName });
      const s = data?.workspace?.slug;
      if (!s) throw new Error("workspace create failed");
      const form = new FormData();
      form.append("file", new Blob([readFileSync(opt.fixture)], { type: "application/pdf" }), manifest.fileName || basename(opt.fixture));
      const res = await fetch(`${opt.base}/api/workspace/${s}/upload-and-embed`, {
        method: "POST",
        body: form,
        signal: AbortSignal.timeout(900_000),
      });
      const j = await res.json().catch(() => ({}));
      if (!res.ok || j?.success !== true) throw new Error(`upload failed HTTP ${res.status}: ${String(j?.error).slice(0, 300)}`);
      return s;
    });
    result.slug = slug;

    const base = await step("baseline snapshot (docs, vectors, grounded chat)", async () => {
      const s = await snapshotWorkspace(slug, manifest);
      const self = compareRoundtrip(s, s, manifest);
      if (!self.ok) throw new Error(`baseline invalid: ${self.reasons.join("; ")}`);
      return s;
    });
    result.baseline = brief(base);

    await step("publish to GitHub (job)", () => runJob(`/knowledge-sync/publish/${slug}`));

    const entry = await step("catalog refresh lists the workspace", async () => {
      const { data } = await api("POST", "/knowledge-sync/catalog/refresh");
      const e = (data?.entries || []).find((x) => x.slug === slug);
      if (!e) throw new Error(`catalog has no entry for ${slug}`);
      if (e.latestVersion !== 1) throw new Error(`latestVersion ${e.latestVersion} != 1`);
      return e;
    });
    rid = entry.randomId;
    writeFileSync(opt.state, JSON.stringify({ names, rid }));
    const wsTag = `ks-${rid}-v1`;
    result.releaseTag = wsTag;

    await step("GitHub: workspace release + CI catalog release published", async () => {
      const { data: r } = await gh("GET", `/repos/${REPO}/releases/tags/${wsTag}`);
      const an = (r.assets || []).map((a) => a.name);
      if (r.draft) throw new Error(`${wsTag} still draft`);
      if (!an.includes("index.json") || !an.includes("preview.bin") || !an.some((n) => /^part-\d+/.test(n)))
        throw new Error(`${wsTag} assets incomplete: ${JSON.stringify(an)}`);
      const cats = (await listReleases()).filter((x) => x.tag_name.startsWith(names.catalogPrefix));
      const pub = cats.filter((x) => !x.draft);
      if (pub.length !== 1 || pub[0].tag_name !== names.catalogReleaseTag)
        throw new Error(`CI catalog releases: ${JSON.stringify(cats.map((x) => [x.tag_name, x.draft]))}`);
      if (!(pub[0].assets || []).some((a) => a.name === "catalog.bin")) throw new Error("catalog.bin missing");
      // Token-free public read path employees use.
      const pubRes = await fetch(`https://github.com/${REPO}/releases/download/${wsTag}/index.json`, {
        signal: AbortSignal.timeout(60_000),
      });
      if (!pubRes.ok) throw new Error(`public index.json HTTP ${pubRes.status}`);
      result.release = { assets: an, catalog: names.catalogReleaseTag };
    });

    await step("delete local workspace (fresh target)", () => deleteWorkspace(slug));
    await step("sync from GitHub (job, confirm)", async () => {
      await api("POST", "/knowledge-sync/catalog/refresh");
      await runJob(`/knowledge-sync/sync/${slug}`, {});
    });
    const synced = await step("compare synced workspace", async () => {
      const s = await snapshotWorkspace(slug, manifest);
      const c = compareRoundtrip(base, s, manifest);
      if (!c.ok) throw new Error(c.reasons.join("; "));
      return s;
    });
    result.synced = brief(synced);

    const archive = await step("local archive export", async () => {
      const { data } = await api("POST", `/knowledge-sync/export/${slug}`, null, { timeoutMs: 900_000 });
      const a = data?.archive;
      if (!a?.name) throw new Error("export returned no archive");
      if (a.rowCount !== base.vectorCount) throw new Error(`export rowCount ${a.rowCount} != ${base.vectorCount}`);
      return a;
    });
    result.archive = { name: archive.name, rowCount: archive.rowCount, bytes: archive.bytes };
    await step("delete local workspace again", () => deleteWorkspace(slug));
    await step("local archive import (preview + confirm)", async () => {
      const { data: p } = await api("POST", "/knowledge-sync/import/preview", { archive: archive.name }, { timeoutMs: 900_000 });
      if (!p?.previewId) throw new Error(`preview: ${JSON.stringify(p).slice(0, 300)}`);
      if ((p.blocking || []).length) throw new Error(`preview blocking: ${JSON.stringify(p.blocking)}`);
      await api("POST", "/knowledge-sync/import/confirm", { previewId: p.previewId }, { timeoutMs: 900_000 });
    });
    const imported = await step("compare imported workspace", async () => {
      const s = await snapshotWorkspace(slug, manifest);
      const c = compareRoundtrip(base, s, manifest);
      if (!c.ok) throw new Error(c.reasons.join("; "));
      return s;
    });
    result.imported = brief(imported);
    result.ok = true;
  } catch (e) {
    result.reasons.push(scrub(e.message));
    log(`FAIL: ${e.message}`);
  } finally {
    try {
      await api("DELETE", "/knowledge-sync/pat", null, { okStatuses: [400, 404, 500] });
    } catch {
      /* best effort */
    }
    try {
      result.cleanup = await cleanup(rid);
      if (result.cleanup.leftReleases.length || result.cleanup.leftTags.length) {
        result.ok = false;
        result.reasons.push("cleanup left CI releases/tags");
      }
    } catch (e) {
      result.ok = false;
      result.reasons.push(`cleanup failed: ${scrub(e.message)}`);
    }
    if (prodBefore) {
      try {
        const after = prodSnapshot(await listReleases(), { names, rid });
        result.productionUntouched = JSON.stringify(after) === JSON.stringify(prodBefore);
        if (!result.productionUntouched) {
          result.ok = false;
          result.reasons.push("releases outside this run changed during the run");
        }
      } catch (e) {
        result.ok = false;
        result.reasons.push(`post snapshot failed: ${scrub(e.message)}`);
      }
    }
  }
  save();
  log(`RESULT ok=${result.ok} tagReusable=${result.tagProbe?.reusable} productionUntouched=${result.productionUntouched} reasons=${JSON.stringify(result.reasons)}`);
  process.exit(result.ok ? 0 : 1);
}

main().catch((e) => {
  console.error(`ks-roundtrip error: ${scrub(e.message)}`);
  process.exit(1);
});
