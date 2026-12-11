// Pure formatter for collector progress payloads (no React).
// Reads structured fields (step, current, total, vlm_k, vlm_n); falls back to the
// legacy English "Parsing page N of M" message and finally to the generic convert text.
const STEP_KEYS = {
  page: "upload.progress.page",
  ocr: "upload.progress.ocr",
  vlm: "upload.progress.vlm",
  vlm_load: "upload.progress.vlmLoad",
  vlm_unload: "upload.progress.vlmUnload",
  fallback: "upload.progress.vlmFallback",
};

const LEGACY_PARSE = /Parsing page (\d+) of (\d+)\.\.\. \(Tesseract OCR\)/;

export function formatProgress(data, t) {
  const convert = t("upload.progress.convert");
  if (!data || typeof data !== "object") return convert;
  const step = typeof data.step === "string" ? data.step : "";
  const key = Object.prototype.hasOwnProperty.call(STEP_KEYS, step)
    ? STEP_KEYS[step]
    : null;
  if (key) {
    return (
      t(key, {
        current: Number(data.current) || 0,
        total: Number(data.total) || 0,
        vlmK: Number(data.vlm_k) || 0,
        vlmN: Number(data.vlm_n) || 0,
      }) || convert
    );
  }
  const message = typeof data.message === "string" ? data.message : "";
  if (!step) {
    const legacy = message.match(LEGACY_PARSE);
    if (legacy) {
      return t("upload.progress.parsing", {
        current: legacy[1],
        total: legacy[2],
      });
    }
  }
  return message.trim() ? message : convert;
}
