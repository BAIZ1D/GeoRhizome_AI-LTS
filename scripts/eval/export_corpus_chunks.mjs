// Eval corpus exporter: workspace LanceDB table -> eval-data/chunks.json
// chunk_key = sha256(NFC text):sha256(source bytes):ordinal. Counts-only stdout.
// Ordinal rule: rows sorted by (source, chunkIndex when present else first-appearance order).
import { createRequire } from "node:module";
import fs from "node:fs";
import path from "node:path";
import crypto from "node:crypto";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const req = createRequire(path.join(root, "georhizome-ai-source/server/package.json"));
const args = process.argv.slice(2);
const opt = (k, d) => {
  const i = args.indexOf(k);
  return i >= 0 ? args[i + 1] : d;
};
const slug = opt("--slug", "eval-hybrid-15");
const lancedbDir = opt("--lancedb-dir", path.join(root, "georhizome-ai-source/server/storage/lancedb"));
const out = path.resolve(opt("--out", path.join(root, ".planning/phases/15-eval-8-gb-acceptance/eval-data/chunks.json")));
const docs = [];
for (let i = 0; i < args.length; i++) if (args[i] === "--doc") docs.push(args[++i]);

if (!out.split(path.sep).includes("eval-data")) {
  console.error("refusing --out outside an eval-data directory");
  process.exit(2);
}
const sha = (b) => crypto.createHash("sha256").update(b).digest("hex");
const srcHash = {};
for (const d of docs) srcHash[path.basename(d)] = sha(fs.readFileSync(d));
const single = docs.length === 1 ? Object.values(srcHash)[0] : null;

await (async () => {
  const lancedb = req("@lancedb/lancedb");
  const db = await lancedb.connect(lancedbDir);
  const tbl = await db.openTable(slug);
  const rows = await tbl.query().limit(1000000).toArray();
  const cols = (await tbl.schema()).fields.map((f) => f.name);
  const hasSparse = cols.includes("sparse_idx") && cols.includes("sparse_val");
  const items = rows.map((r, i) => {
    const sp = r.sparse_idx ? Array.from(r.sparse_idx) : [];
    const src = String(r.title || r.docSource || r.url || "doc");
    return {
      i, text: String(r.text || "").normalize("NFC"), id: r.id, src,
      ci: Number.isFinite(Number(r.chunkIndex)) ? Number(r.chunkIndex) : i,
      sparse: hasSparse && sp.length > 0,
    };
  });
  items.sort((a, b) => (a.src < b.src ? -1 : a.src > b.src ? 1 : a.ci - b.ci));
  const map = {};
  const ord = {};
  let missing = 0;
  for (const it of items) {
    ord[it.src] = ord[it.src] ?? 0;
    const sh = single || Object.entries(srcHash).find(([n]) => it.src.includes(n.replace(/\.md$/, "")))?.[1] || sha(it.src);
    const key = `${sha(Buffer.from(it.text, "utf8"))}:${sh}:${ord[it.src]++}`;
    map[key] = { text: it.text, lancedb_id: it.id, has_sparse: it.sparse };
    if (!it.sparse) missing++;
  }
  fs.mkdirSync(path.dirname(out), { recursive: true });
  fs.writeFileSync(out, JSON.stringify(map));
  console.log(JSON.stringify({ chunk_count: items.length, sparse_missing: missing, columns_sparse: hasSparse }));
  if (missing) process.exit(3);
})().catch((e) => { console.error(String(e.message || e)); process.exit(1); });
