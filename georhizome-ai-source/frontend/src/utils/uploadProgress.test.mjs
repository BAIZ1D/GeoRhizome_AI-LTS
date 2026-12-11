import test from "node:test";
import assert from "node:assert/strict";
import { formatProgress } from "./uploadProgress.mjs";
import ja from "../locales/ja/common.js";
import en from "../locales/en/common.js";

function makeT(dict) {
  return (key, vars = {}) => {
    const val = key.split(".").reduce((o, k) => o?.[k], dict);
    if (typeof val !== "string") return key;
    return val.replace(/\{\{(\w+)\}\}/g, (_, k) => String(vars[k] ?? ""));
  };
}
const tJa = makeT(ja);
const tEn = makeT(en);

test("vlm step fills Japanese template", () => {
  const out = formatProgress(
    { step: "vlm", current: 2, total: 5, vlm_k: 3, vlm_n: 8 },
    tJa
  );
  assert.ok(out.includes("図・画像の理解"));
  assert.equal(out, "ページ 2/5 を解析中（図・画像の理解 3/8）");
});

test("vlm step in English", () => {
  assert.equal(
    formatProgress(
      { step: "vlm", current: 1, total: 2, vlm_k: 1, vlm_n: 4 },
      tEn
    ),
    "Page 1/2 (reading pictures/figures 1/4)"
  );
});

for (const step of ["page", "ocr", "vlm_load", "vlm_unload", "fallback"]) {
  test(`step ${step} returns non-empty text`, () => {
    for (const t of [tJa, tEn]) {
      const out = formatProgress({ step, current: 1, total: 3 }, t);
      assert.ok(out.length > 0);
      assert.ok(!out.startsWith("upload.progress."));
    }
  });
}

test("legacy payload without step never blank", () => {
  assert.equal(
    formatProgress({ current: 1, total: 4 }, tJa),
    ja.upload.progress.convert
  );
  assert.equal(
    formatProgress({ current: 1, total: 4, message: "" }, tJa),
    ja.upload.progress.convert
  );
});

test("legacy English parsing message still renders", () => {
  assert.equal(
    formatProgress(
      {
        current: 2,
        total: 9,
        message: "Parsing page 2 of 9... (Tesseract OCR)",
      },
      tJa
    ),
    "ページ 2/9 を解析中... (Tesseract OCR)"
  );
});

test("unknown step returns raw message, else convert", () => {
  assert.equal(formatProgress({ step: "zzz", message: "hello" }, tJa), "hello");
  assert.equal(
    formatProgress({ step: "zzz" }, tJa),
    ja.upload.progress.convert
  );
  assert.equal(formatProgress(null, tJa), ja.upload.progress.convert);
});
