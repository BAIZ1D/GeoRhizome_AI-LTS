#!/usr/bin/env node
// Workspace/chat persistence across a stack restart (phase 17, G5). Node 18, no dependencies.
//   seed:   create workspace persist-<run id>, send one chat, store {slug, prompt, responseText, chatCount}
//   verify: the workspace and the same prompt/response pair are returned after the restart
// CI only (needs a running server).
import { readFileSync, writeFileSync } from "node:fs";
import { pathToFileURL } from "node:url";
import { streamChat } from "./e2e_lib.mjs";

const DEFAULT_BASE = "http://127.0.0.1:3001"; // same default as e2e_japanese.mjs (host-side CI)

export function parseArgs(argv) {
  const o = { phase: null, state: "persistence_state.json", base: DEFAULT_BASE };
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (a === "--phase") o.phase = argv[++i];
    else if (a === "--state") o.state = argv[++i];
    else if (a === "--base") o.base = argv[++i];
  }
  return o;
}

export function workspaceName(env = process.env) {
  return `persist-${env.GITHUB_RUN_ID || Date.now()}`;
}

export function comparePersistence(state, workspaces, history) {
  const reasons = [];
  const ws = Array.isArray(workspaces) ? workspaces : [];
  const hist = Array.isArray(history) ? history : [];
  if (!ws.some((w) => w?.slug === state?.slug)) reasons.push(`workspace ${state?.slug} missing after restart`);
  const users = hist.filter((m) => m?.role === "user");
  const pair = users.some(
    (u) =>
      u.content === state?.prompt &&
      hist.some((a) => a?.role === "assistant" && a.chatId === u.chatId && a.content === state?.responseText)
  );
  if (!pair) reasons.push("seeded chat (same prompt and response) missing after restart");
  if (users.length < (state?.chatCount ?? 1)) reasons.push(`chat count ${users.length} < seeded ${state?.chatCount}`);
  return { ok: reasons.length === 0, reasons };
}

async function getJson(url) {
  const res = await fetch(url, { signal: AbortSignal.timeout(60_000) });
  if (!res.ok) throw new Error(`GET ${url} HTTP ${res.status}`);
  return res.json();
}

async function seed(o) {
  const name = workspaceName();
  const res = await fetch(`${o.base}/api/workspace/new`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name }),
    signal: AbortSignal.timeout(60_000),
  });
  const slug = (await res.json().catch(() => ({})))?.workspace?.slug;
  if (!slug) throw new Error(`workspace create failed (HTTP ${res.status})`);
  const prompt = `永続化テスト ${name}: 「はい」とだけ答えてください。`;
  await streamChat(o.base, slug, prompt);
  // Store what the server persisted (not the raw stream), so verify compares like with like.
  const { history } = await getJson(`${o.base}/api/workspace/${slug}/chats`);
  const users = (history || []).filter((m) => m?.role === "user");
  const mine = users.find((u) => u.content === prompt);
  const answer = (history || []).find((m) => m?.role === "assistant" && m.chatId === mine?.chatId);
  if (!mine || typeof answer?.content !== "string") throw new Error("seeded chat not found in /chats before restart");
  const state = { slug, prompt, responseText: answer.content, chatId: mine.chatId, chatCount: users.length };
  writeFileSync(o.state, JSON.stringify(state, null, 2));
  console.log(`[persist] seeded ${slug} chat ${mine.chatId} (${users.length} chats)`);
}

async function verify(o) {
  const state = JSON.parse(readFileSync(o.state, "utf8"));
  const { workspaces } = await getJson(`${o.base}/api/workspaces`);
  let history = [];
  try {
    history = (await getJson(`${o.base}/api/workspace/${state.slug}/chats`)).history;
  } catch (e) {
    console.log(`[persist] chats fetch failed: ${e.message}`);
  }
  const r = comparePersistence(state, workspaces, history);
  writeFileSync(o.state.replace(/\.json$/, "") + ".verify.json", JSON.stringify({ state, ...r }, null, 2));
  console.log(`[persist] verify ok=${r.ok} ${r.reasons.join("; ")}`);
  return r.ok;
}

async function main() {
  const o = parseArgs(process.argv.slice(2));
  if (o.phase === "seed") await seed(o);
  else if (o.phase === "verify") process.exit((await verify(o)) ? 0 : 1);
  else {
    console.error("usage: persistence_check.mjs --phase seed|verify [--state file] [--base url]");
    process.exit(2);
  }
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  main().catch((e) => {
    console.error(`[persist] error: ${e.message}`);
    process.exit(1);
  });
}
