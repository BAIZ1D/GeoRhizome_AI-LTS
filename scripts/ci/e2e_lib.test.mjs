import test from "node:test";
import assert from "node:assert/strict";
import {
  jaRatio,
  percentile,
  parseSse,
  assertGrounded,
} from "./e2e_lib.mjs";

const manifest = { expectKeyword: "猫", minJaRatio: 0.4, minSources: 1 };

test("jaRatio counts ja chars over non-space chars", () => {
  assert.equal(jaRatio("猫です abc"), 3 / 6);
});
test("jaRatio empty is 0", () => {
  assert.equal(jaRatio("  "), 0);
});
test("percentile nearest-rank", () => {
  assert.equal(percentile([5, 1, 3, 2, 4], 50), 3);
  assert.equal(percentile([1, 2, 3, 4, 5, 6, 7, 8, 9, 10], 95), 10);
});
test("percentile empty is null", () => {
  assert.equal(percentile([], 95), null);
});
test("parseSse parses and ignores malformed", () => {
  const r = parseSse('data: {"a":1}\n\ndata: {bad\ndata: {"close":true}\n');
  assert.deepEqual(r, [{ a: 1 }, { close: true }]);
});
test("assertGrounded passes on good response", () => {
  const chunks = [
    { textResponse: "語り手は" },
    { textResponse: "猫です", close: false },
    { close: true, sources: [{ id: 1 }] },
  ];
  const r = assertGrounded({ chunks, manifest });
  assert.equal(r.ok, true);
  assert.equal(r.sourceCount, 1);
});
test("assertGrounded reports reasons", () => {
  const chunks = [
    { textResponse: "hello world" },
    { close: true, sources: [] },
  ];
  const r = assertGrounded({ chunks, manifest });
  assert.equal(r.ok, false);
  assert.equal(r.reasons.length, 3);
});
