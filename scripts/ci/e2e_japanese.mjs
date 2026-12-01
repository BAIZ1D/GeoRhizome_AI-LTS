#!/usr/bin/env node
// Japanese scanned-PDF E2E driver (D-05, D-06). Node 18, no dependencies.
// Never run on the dev Mac (no server there, D-14); CI only.
import { readFileSync, writeFileSync } from "node:fs";
import { basename } from "node:path";
import { answerText, assertGrounded, parseSse, percentile } from "./e2e_lib.mjs";

const USAGE = `Usage: node scripts/ci/e2e_japanese.mjs [options]

  --base <url>          Server base URL (default http://127.0.0.1:3001)
  --fixture <pdf>       Fixture PDF (default scripts/ci/fixtures/ja_scan.pdf)
  --manifest <json>     Fixture manifest (default scripts/ci/fixtures/ja_scan.json)
  --warm-requests <n>   Warm chat requests after the cold one (default 8)
  --out <json>          Result JSON path (default e2e_japanese.json)
  --deadline-s <n>      Seconds to wait for the server to come online (default 1800)
  -h, --help            Show this help

Latencies are INFORMATIONAL end-to-end chat latency; the D-17 decision metric
is the reranker warm p95 from the measure report.`;

function parseArgs(argv) {
  const o = {
    base: "http://127.0.0.1:3001",
    fixture: "scripts/ci/fixtures/ja_scan.pdf",
    manifest: "scripts/ci/fixtures/ja_scan.json",
    warmRequests: 8,
    out: "e2e_japanese.json",
    deadlineS: 1800,
  };
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    const v = () => argv[++i];
    if (a === "--base") o.base = v();
    else if (a === "--fixture") o.fixture = v();
    else if (a === "--manifest") o.manifest = v();
    else if (a === "--warm-requests") o.warmRequests = Number(v());
    else if (a === "--out") o.out = v();
    else if (a === "--deadline-s") o.deadlineS = Number(v());
  }
  return o;
}

const argv = process.argv.slice(2);
if (argv.includes("--help") || argv.includes("-h")) {
  console.log(USAGE);
  process.exit(0);
}

const opts = parseArgs(argv);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function waitOnline() {
  const end = Date.now() + opts.deadlineS * 1000;
  while (Date.now() < end) {
    try {
      const res = await fetch(`${opts.base}/api/ping`, {
        signal: AbortSignal.timeout(10_000),
      });
      if (res.ok) return;
    } catch (e) {
      console.log(
        `[e2e] ping failed: ${e?.name}: ${e?.message} cause=${e?.cause?.code ?? e?.cause ?? ""}`
      );
    }
    await sleep(3000);
  }
  throw new Error("server did not come online before deadline");
}

async function chat(slug, message) {
  const t0 = Date.now();
  const res = await fetch(`${opts.base}/api/workspace/${slug}/stream-chat`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ message }),
    signal: AbortSignal.timeout(600_000),
  });
  if (!res.ok || !res.body) throw new Error(`stream-chat HTTP ${res.status}`);
  const decoder = new TextDecoder();
  let buf = "";
  const chunks = [];
  let closed = false;
  for await (const part of res.body) {
    buf += decoder.decode(part, { stream: true });
    const cut = buf.lastIndexOf("\n\n");
    if (cut === -1) continue;
    const parsed = parseSse(buf.slice(0, cut));
    buf = buf.slice(cut + 2);
    for (const c of parsed) {
      chunks.push(c);
      if (c.close === true) closed = true;
    }
    if (closed) break;
  }
  if (!closed) chunks.push(...parseSse(buf));
  return { ms: Date.now() - t0, chunks };
}

async function main() {
  const manifest = JSON.parse(readFileSync(opts.manifest, "utf8"));
  const result = {
    upload_ms: null,
    cold_ms: null,
    warm_ms: [],
    warm_p50_ms: null,
    warm_p95_ms: null,
    grounded: false,
    reasons: [],
    chats: [],
    source_count: 0,
    ja_ratio: 0,
  };
  const finish = (code) => {
    writeFileSync(opts.out, JSON.stringify(result, null, 2));
    console.log(
      `E2E grounded=${result.grounded} upload_ms=${result.upload_ms} cold_ms=${result.cold_ms} warm_p95_ms=${result.warm_p95_ms}`
    );
    process.exit(code);
  };

  console.log("[e2e] waiting for /api/ping");
  await waitOnline();
  console.log("[e2e] server online; creating workspace");

  const name = `e2e-ja-${new Date().toISOString().replace(/[:.]/g, "-")}`;
  const wsRes = await fetch(`${opts.base}/api/workspace/new`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name }),
    signal: AbortSignal.timeout(60_000),
  });
  const wsJson = await wsRes.json().catch(() => ({}));
  const slug = wsJson?.workspace?.slug;
  if (!slug) {
    result.reasons.push(`workspace create failed (HTTP ${wsRes.status})`);
    finish(1);
  }

  console.log(`[e2e] workspace ${slug}; uploading fixture`);
  const pdf = readFileSync(opts.fixture);
  const form = new FormData();
  form.append(
    "file",
    new Blob([pdf], { type: "application/pdf" }),
    manifest.fileName || basename(opts.fixture)
  );
  const u0 = Date.now();
  const upRes = await fetch(
    `${opts.base}/api/workspace/${slug}/upload-and-embed`,
    { method: "POST", body: form, signal: AbortSignal.timeout(900_000) }
  );
  result.upload_ms = Date.now() - u0;
  const upJson = await upRes.json().catch(() => ({}));
  if (!upRes.ok || upJson?.success !== true) {
    const err = String(upJson?.error ?? "");
    const codes = err.match(/UPLOAD_E_[A-Z_]+/g) || [];
    console.error(
      `upload failed HTTP ${upRes.status} codes=${codes.join(",") || "none"} error=${err.slice(0, 300)}`
    );
    result.reasons.push(
      `upload failed (HTTP ${upRes.status}): ${err.slice(0, 300)}`
    );
    finish(1);
  }

  console.log(`[e2e] upload done in ${result.upload_ms} ms; starting chats`);
  let allOk = true;
  const total = 1 + Math.max(0, opts.warmRequests);
  for (let i = 0; i < total; i++) {
    console.log(`[e2e] chat ${i + 1}/${total}`);
    const { ms, chunks } = await chat(slug, manifest.question);
    if (i === 0) result.cold_ms = ms;
    else result.warm_ms.push(ms);
    const g = assertGrounded({ chunks, manifest });
    console.log(
      `[e2e] chat ${i + 1} ms=${ms} ok=${g.ok} think=${chunks.some((c) => typeof c?.textResponse === "string" && c.textResponse.includes("<think>"))} jaRatio=${g.jaRatio.toFixed(3)} sources=${g.sourceCount} reasons=${JSON.stringify(g.reasons)} visible="${answerText(chunks).slice(0, 160).replace(/\s+/g, " ")}"`
    );
    {
      // Raw stream text (incl. <think>) for every chat: diagnosis only, not a gate.
      const raw = chunks
        .map((c) => (typeof c?.textResponse === "string" ? c.textResponse : ""))
        .join("");
      result.chats.push({
        index: i,
        ms,
        ok: g.ok,
        think: raw.includes("<think>"),
        think_closed: raw.includes("</think>"),
        reasons: g.reasons,
        visible: answerText(chunks).slice(0, 3000),
        raw: raw.slice(0, 12000),
      });
      if (!g.ok)
        console.log(
          `[e2e] chat ${i + 1} raw (${raw.length} chars, tail): ${raw.slice(-1500).replace(/\s+/g, " ")}`
        );
    }
    if (i === 0) {
      result.source_count = g.sourceCount;
      result.ja_ratio = g.jaRatio;
      const text = chunks.map((c) => c.textResponse || "").join("");
      console.log(`answer excerpt: ${text.slice(0, 200)}`);
      result.answer_raw = text.slice(0, 3000);
      result.answer_visible = answerText(chunks).slice(0, 3000);
      const closing = chunks.filter((c) => c && c.close === true).pop();
      result.source_snippets = (closing?.sources || [])
        .slice(0, 3)
        .map((x) => String(x?.text ?? "").slice(0, 400));
    }
    if (!g.ok) {
      allOk = false;
      for (const r of g.reasons) {
        const tagged = `request ${i}: ${r}`;
        if (!result.reasons.includes(tagged)) result.reasons.push(tagged);
      }
    }
  }
  result.warm_p50_ms = percentile(result.warm_ms, 50);
  result.warm_p95_ms = percentile(result.warm_ms, 95);
  result.grounded = allOk;
  finish(allOk ? 0 : 1);
}

main().catch((e) => {
  console.error(`E2E error: ${e.message}`);
  process.exit(1);
});
