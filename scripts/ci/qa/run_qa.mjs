#!/usr/bin/env node
// QA driver (phase 22, D5/D6). Node 18+, no dependencies.
// PRIVACY: the repo and CI logs are public. Question/answer text goes ONLY to private files under
// --workdir (answers.jsonl, deleted by the workflow in always()). stdout/stderr carry ids, booleans,
// timings and HTTP codes only.
import { spawnSync } from "node:child_process";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { basename, dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { answerText, streamChat } from "../e2e_lib.mjs";

const HERE = dirname(fileURLToPath(import.meta.url));

const USAGE = `Usage: node scripts/ci/qa/run_qa.mjs --qa-dir <dir> --workdir <dir> [options]

  --qa-dir <dir>        Decrypted bundle dir (qa.json + PDFs)
  --workdir <dir>       Private dir for answers.jsonl (never uploaded)
  --base <url>          Server base URL (default http://127.0.0.1:3001)
  --timeout-s <n>       Per-question timeout seconds (default 600)
  --deadline-s <n>      Seconds to wait for /api/ping (default 1800)
  --python <exe>        Python for score_qa.py (default python3 / python)
  --out <jsonl>         Metrics jsonl from scorer (default <workdir>/../qa-metrics.jsonl)
  --summary <json>      Summary json from scorer (default <workdir>/../summary.json)
  --no-score            Only collect answers
  -h, --help`;

export function parseArgs(argv) {
  const o = {
    base: "http://127.0.0.1:3001",
    timeoutS: 600,
    deadlineS: 1800,
    python: process.platform === "win32" ? "python" : "python3",
    score: true,
  };
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    const v = () => argv[++i];
    if (a === "--qa-dir") o.qaDir = v();
    else if (a === "--workdir") o.workdir = v();
    else if (a === "--base") o.base = v();
    else if (a === "--timeout-s") o.timeoutS = Number(v());
    else if (a === "--deadline-s") o.deadlineS = Number(v());
    else if (a === "--python") o.python = v();
    else if (a === "--out") o.out = v();
    else if (a === "--summary") o.summary = v();
    else if (a === "--no-score") o.score = false;
    else if (a === "-h" || a === "--help") o.help = true;
  }
  return o;
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function waitOnline(base, deadlineS) {
  const end = Date.now() + deadlineS * 1000;
  while (Date.now() < end) {
    try {
      const res = await fetch(`${base}/api/ping`, {
        signal: AbortSignal.timeout(10_000),
      });
      if (res.ok) return;
    } catch {
      /* retry */
    }
    await sleep(3000);
  }
  throw new Error("server did not come online before deadline");
}

async function postFile(url, qaDir, file, timeoutMs) {
  const form = new FormData();
  form.append(
    "file",
    new Blob([readFileSync(join(qaDir, file))], { type: "application/pdf" }),
    basename(file)
  );
  const res = await fetch(url, {
    method: "POST",
    body: form,
    signal: AbortSignal.timeout(timeoutMs),
  });
  const json = await res.json().catch(() => ({}));
  return { status: res.status, ok: res.ok, json };
}

function numericMetrics(m) {
  const out = {};
  for (const [k, v] of Object.entries(m || {})) {
    if (typeof v === "number" && Number.isFinite(v)) out[k] = v;
  }
  return out;
}

/** Run the whole QA flow; returns { answersPath, count }. Logs only ids/codes/timings. */
export async function runQa(opts, log = console.log) {
  const questions = JSON.parse(
    readFileSync(join(opts.qaDir, "qa.json"), "utf8")
  );
  mkdirSync(opts.workdir, { recursive: true });
  const answersPath = join(opts.workdir, "answers.jsonl");
  writeFileSync(answersPath, "");
  const timeoutMs = opts.timeoutS * 1000;

  log("[qa] waiting for /api/ping");
  await waitOnline(opts.base, opts.deadlineS);

  const name = `qa-${new Date().toISOString().replace(/[:.]/g, "-")}`;
  const wsRes = await fetch(`${opts.base}/api/workspace/new`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name }),
    signal: AbortSignal.timeout(60_000),
  });
  const slug = (await wsRes.json().catch(() => ({})))?.workspace?.slug;
  if (!slug) throw new Error(`workspace create failed (HTTP ${wsRes.status})`);
  log(`[qa] workspace created (HTTP ${wsRes.status})`);

  // Embedded files first (each uploaded once).
  const embedFiles = [
    ...new Set(questions.filter((q) => q.path === "embed").map((q) => q.file)),
  ];
  for (const f of embedFiles) {
    const t0 = Date.now();
    const r = await postFile(
      `${opts.base}/api/workspace/${slug}/upload-and-embed`,
      opts.qaDir,
      f,
      900_000
    );
    log(
      `[qa] embed ${f} http=${r.status} success=${r.json?.success === true} ms=${Date.now() - t0}`
    );
    if (!r.ok || r.json?.success !== true)
      throw new Error(`embed failed for ${f} (HTTP ${r.status})`);
  }

  // Attachment questions grouped by file, preserving first-seen order.
  const attachFiles = [
    ...new Set(questions.filter((q) => q.path === "attach").map((q) => q.file)),
  ];
  const byFile = (f) => questions.filter((q) => q.path === "attach" && q.file === f);
  const runQuestion = async (q, noticeFor) => {
    let res;
    try {
      res = await streamChat(opts.base, slug, q.question, timeoutMs);
    } catch (e) {
      log(`[qa] ${q.id} error=${e?.name || "Error"}`);
      res = { ms: timeoutMs, chunks: [] };
    }
    const { ms, chunks } = res;
    const first = chunks.find(
      (c) => typeof c?.textResponse === "string" && c.textResponse.length
    );
    const closing = chunks.filter((c) => c && c.close === true).pop();
    const notices = chunks
      .filter((c) => c?.type === "attachmentNotice")
      .map((c) => String(c.code));
    const row = {
      id: q.id,
      answer: answerText(chunks),
      ms,
      notice_codes: notices.length ? notices : noticeFor || [],
      metrics: numericMetrics(closing?.metrics),
    };
    const { appendFileSync } = await import("node:fs");
    appendFileSync(answersPath, JSON.stringify(row) + "\n");
    log(`[qa] ${q.id} ms=${ms} notices=${notices.join(",") || "-"}`);
  };

  for (const q of questions.filter((x) => x.path === "embed")) await runQuestion(q);

  for (const f of attachFiles) {
    // Workspace-level parsed files are shared: clear previous attachments first.
    const listRes = await fetch(`${opts.base}/api/workspace/${slug}/parsed-files`, {
      signal: AbortSignal.timeout(60_000),
    });
    const listed = (await listRes.json().catch(() => ({})))?.files || [];
    if (listed.length) {
      const del = await fetch(
        `${opts.base}/api/workspace/${slug}/delete-parsed-files`,
        {
          method: "DELETE",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ fileIds: listed.map((x) => x.id) }),
          signal: AbortSignal.timeout(60_000),
        }
      );
      log(`[qa] cleared ${listed.length} parsed file(s) http=${del.status}`);
    }
    const t0 = Date.now();
    const r = await postFile(
      `${opts.base}/api/workspace/${slug}/parse`,
      opts.qaDir,
      f,
      900_000
    );
    log(`[qa] parse ${f} http=${r.status} ms=${Date.now() - t0}`);
    if (!r.ok || r.json?.success !== true)
      throw new Error(`parse failed for ${f} (HTTP ${r.status})`);
    for (const q of byFile(f)) await runQuestion(q);
  }
  return { answersPath, count: questions.length };
}

function score(opts, answersPath, log) {
  const out = opts.out || resolve(opts.workdir, "..", "qa-metrics.jsonl");
  const summary = opts.summary || resolve(opts.workdir, "..", "summary.json");
  const r = spawnSync(
    opts.python,
    [
      join(HERE, "score_qa.py"),
      "--qa", join(opts.qaDir, "qa.json"),
      "--answers", answersPath,
      "--out", out,
      "--summary", summary,
    ],
    { encoding: "utf8", env: { ...process.env, PYTHONUTF8: "1" } }
  );
  if (r.status !== 0) {
    log(`[qa] scorer exit ${r.status}`); // stderr withheld: could echo answer text
    return 1;
  }
  // Public, numeric-only companion: ids, timings, notice codes, llama metrics (never text).
  const timings = readFileSync(answersPath, "utf8")
    .split("\n")
    .filter((l) => l.trim())
    .map((l) => {
      const a = JSON.parse(l);
      return JSON.stringify({
        id: a.id, ms: a.ms, notice_codes: a.notice_codes, metrics: a.metrics,
      });
    });
  writeFileSync(resolve(dirname(out), "qa-timings.jsonl"), timings.join("\n") + "\n");
  for (const line of readFileSync(out, "utf8").split("\n")) {
    if (!line.trim()) continue;
    const m = JSON.parse(line);
    log(`${m.id} ${m.pass ? "pass" : "fail"}`);
  }
  return 0;
}

async function main() {
  const opts = parseArgs(process.argv.slice(2));
  if (opts.help || !opts.qaDir || !opts.workdir) {
    console.log(USAGE);
    process.exit(opts.help ? 0 : 2);
  }
  try {
    const { answersPath } = await runQa(opts);
    if (opts.score) process.exit(score(opts, answersPath, console.log));
  } catch (e) {
    console.error(`[qa] error: ${e.message}`);
    process.exit(1);
  }
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  main();
}
