import test from "node:test";
import assert from "node:assert/strict";
import { createServer } from "node:http";
import { spawn, spawnSync } from "node:child_process";
import { mkdtempSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { parseArgs } from "./run_qa.mjs";

const HERE = dirname(fileURLToPath(import.meta.url));
const SECRET_Q = "機密質問テキスト第三十二条とは";
const SECRET_A = "機密回答テキストです";

function stub() {
  const calls = [];
  let parsed = [];
  const srv = createServer((req, res) => {
    const chunks = [];
    req.on("data", (c) => chunks.push(c));
    req.on("end", () => {
      calls.push(`${req.method} ${req.url}`);
      const json = (o, code = 200) => {
        res.writeHead(code, { "Content-Type": "application/json" });
        res.end(JSON.stringify(o));
      };
      if (req.url === "/api/ping") return json({ online: true });
      if (req.url === "/api/workspace/new") return json({ workspace: { slug: "w1" } });
      if (req.url.endsWith("/upload-and-embed")) return json({ success: true });
      if (req.url.endsWith("/parse")) {
        parsed = [{ id: 7 }];
        return json({ success: true, files: parsed });
      }
      if (req.url.endsWith("/parsed-files")) return json({ files: parsed });
      if (req.url.endsWith("/delete-parsed-files")) {
        parsed = [];
        res.writeHead(200);
        return res.end();
      }
      if (req.url.endsWith("/stream-chat")) {
        res.writeHead(200, { "Content-Type": "text/event-stream" });
        res.write(`data: ${JSON.stringify({ type: "attachmentNotice", code: "tiered", close: false })}\n\n`);
        res.write(`data: ${JSON.stringify({ textResponse: SECRET_A, close: false })}\n\n`);
        res.write(`data: ${JSON.stringify({ close: true, sources: [], metrics: { completion_tokens: 5, duration: 1.5, model: "x" } })}\n\n`);
        return res.end();
      }
      res.writeHead(404);
      res.end();
    });
  });
  return new Promise((ok) => srv.listen(0, "127.0.0.1", () => ok({ srv, calls, port: srv.address().port })));
}

function run(args) {
  return new Promise((ok) => {
    const p = spawn(process.execPath, [join(HERE, "run_qa.mjs"), ...args], { stdio: "pipe" });
    let out = "";
    p.stdout.on("data", (d) => (out += d));
    p.stderr.on("data", (d) => (out += d));
    p.on("close", (code) => ok({ code, out }));
  });
}

test("parseArgs defaults and flags", () => {
  const o = parseArgs(["--qa-dir", "a", "--workdir", "b", "--timeout-s", "5", "--no-score"]);
  assert.equal(o.timeoutS, 5);
  assert.equal(o.score, false);
  assert.equal(o.base, "http://127.0.0.1:3001");
  assert.equal(parseArgs([]).timeoutS, 600);
});

test("driver output never contains question or answer text", async () => {
  const { srv, calls, port } = await stub();
  const dir = mkdtempSync(join(tmpdir(), "qa-"));
  const qaDir = join(dir, "qa");
  mkdirSync(qaDir);
  writeFileSync(join(qaDir, "a.pdf"), "%PDF-1.4 stub");
  writeFileSync(join(qaDir, "b.pdf"), "%PDF-1.4 stub");
  writeFileSync(
    join(qaDir, "qa.json"),
    JSON.stringify([
      { id: "e1", path: "embed", file: "a.pdf", type: "fact", lang: "ja", question: SECRET_Q, all_of: [[SECRET_A]], none_of: [] },
      { id: "t1", path: "attach", file: "b.pdf", type: "fact", lang: "ja", question: SECRET_Q, all_of: [[SECRET_A]], none_of: [] },
      { id: "r1", path: "attach", file: "b.pdf", type: "refuse", lang: "ja", question: SECRET_Q, all_of: [], none_of: [], absent: [] },
    ])
  );
  const work = join(dir, "work");
  const py = spawnSync("python3", ["--version"]).status === 0 ? "python3" : null;
  const r = await run([
    "--qa-dir", qaDir, "--workdir", work, "--base", `http://127.0.0.1:${port}`,
    "--deadline-s", "10", "--timeout-s", "30",
    ...(py ? ["--python", py] : ["--no-score"]),
  ]);
  srv.close();
  assert.equal(r.code, 0, r.out);
  assert.ok(!r.out.includes(SECRET_Q) && !r.out.includes(SECRET_A), "stdout leaked text");
  for (const id of ["e1", "t1", "r1"]) assert.match(r.out, new RegExp(`\\b${id}\\b`));
  if (py) {
    assert.match(r.out, /^e1 (pass|fail)$/m);
    const pub = readFileSync(join(dir, "qa-timings.jsonl"), "utf8") + readFileSync(join(dir, "qa-metrics.jsonl"), "utf8");
    assert.ok(!pub.includes(SECRET_A) && !pub.includes(SECRET_Q), "public metrics leaked text");
    assert.match(pub, /tiered/);
  }
  // private file does hold the answer; attach path cleared parsed files before parsing
  assert.ok(readFileSync(join(work, "answers.jsonl"), "utf8").includes(SECRET_A));
  assert.ok(calls.some((c) => c.endsWith("/parse")));
  assert.ok(calls.some((c) => c.endsWith("/upload-and-embed")));
});
