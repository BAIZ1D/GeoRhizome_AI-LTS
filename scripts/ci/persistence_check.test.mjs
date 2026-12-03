import test from "node:test";
import assert from "node:assert/strict";
import { comparePersistence, parseArgs, workspaceName } from "./persistence_check.mjs";

const state = { slug: "persist-42", prompt: "こんにちは", responseText: "はい", chatCount: 1 };
const ws = [{ slug: "other" }, { slug: "persist-42" }];
const hist = [
  { role: "user", content: "こんにちは", chatId: 7 },
  { role: "assistant", content: "はい", chatId: 7 },
];

test("passes when workspace, prompt/response pair and count survive", () => {
  const r = comparePersistence(state, ws, hist);
  assert.equal(r.ok, true);
  assert.deepEqual(r.reasons, []);
});

test("fails when the workspace slug is missing", () => {
  const r = comparePersistence(state, [{ slug: "other" }], hist);
  assert.equal(r.ok, false);
  assert.match(r.reasons.join(" "), /workspace persist-42 missing/);
});

test("fails when no chat has the same prompt and response", () => {
  const r = comparePersistence(state, ws, [
    { role: "user", content: "こんにちは", chatId: 7 },
    { role: "assistant", content: "違う", chatId: 7 },
  ]);
  assert.equal(r.ok, false);
  assert.match(r.reasons.join(" "), /seeded chat/);
});

test("fails when prompt and response belong to different chats", () => {
  const r = comparePersistence(state, ws, [
    { role: "user", content: "こんにちは", chatId: 7 },
    { role: "assistant", content: "はい", chatId: 8 },
  ]);
  assert.equal(r.ok, false);
});

test("fails when fewer chats than seeded", () => {
  const r = comparePersistence({ ...state, chatCount: 2 }, ws, hist);
  assert.equal(r.ok, false);
  assert.match(r.reasons.join(" "), /chat count 1 < seeded 2/);
});

test("fails on empty / malformed inputs without throwing", () => {
  const r = comparePersistence(state, undefined, undefined);
  assert.equal(r.ok, false);
  assert.ok(r.reasons.length >= 2);
});

test("parseArgs reads phase, state and base", () => {
  const o = parseArgs(["--phase", "verify", "--state", "s.json", "--base", "http://h:1"]);
  assert.equal(o.phase, "verify");
  assert.equal(o.state, "s.json");
  assert.equal(o.base, "http://h:1");
});

test("workspaceName uses GITHUB_RUN_ID when present", () => {
  assert.equal(workspaceName({ GITHUB_RUN_ID: "99" }), "persist-99");
  assert.match(workspaceName({}), /^persist-\d+$/);
});
