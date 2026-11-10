/* eslint-env jest */
const fs = require("fs");
const path = require("path");

const DIR = path.resolve(
  __dirname,
  "../../../../frontend/src/components/KnowledgeSync"
);
const read = (f) => fs.readFileSync(path.join(DIR, f), "utf8");

describe("14-11 gap 2: SparseResultAdvisory completion", () => {
  const src = read("SparseAdvisory.jsx");
  const result = src.slice(src.indexOf("export function SparseResultAdvisory"));

  it("renders the success key after an observed running->completed job", () => {
    expect(result).toContain('t("sparseIndex.rebuild.success")');
    expect(result).toContain("sawRunning");
    expect(result).toMatch(/jobState === "completed"/);
    expect(result).toMatch(/jobState === "running"\) setSawRunning\(true\)/);
  });

  it("does not derive completion from sparseStatus", () => {
    expect(src).not.toMatch(/\bsparseStatus\b/);
  });

  it("calls all hooks before the needs_rebuild early return", () => {
    const early = result.indexOf(
      'if (sparse?.state !== "needs_rebuild") return null'
    );
    expect(early).toBeGreaterThan(0);
    expect(result.indexOf("useSparseStatus(slug)")).toBeLessThan(early);
    expect(result.indexOf("useState(false)")).toBeLessThan(early);
    expect(result.indexOf("useEffect(")).toBeLessThan(early);
  });
});

describe("14-11 gap 3: LocalArchivePanel preview field guards", () => {
  const src = read("LocalArchivePanel.jsx");

  it("guards version, docs and size with Number.isFinite", () => {
    expect(src).toContain("Number.isFinite(preview.versionId) &&");
    expect(src).toContain("Number.isFinite(preview.docCount) &&");
    expect(src).toContain("Number.isFinite(sizeVal) &&");
    expect(src).toContain("humanFileSize(sizeVal)");
    expect(src).not.toContain(
      "humanFileSize(preview.archiveBytes ?? preview.sizeBytes)"
    );
  });

  it("has no unguarded versionId/docCount render", () => {
    for (const expr of ["{preview.versionId}", "{preview.docCount}"]) {
      const field = expr.slice(1, -1);
      let i = src.indexOf(expr);
      expect(i).toBeGreaterThan(0);
      while (i !== -1) {
        const guard = src.lastIndexOf(`Number.isFinite(${field}) &&`, i);
        expect(guard).toBeGreaterThan(-1);
        expect(i - guard).toBeLessThan(250);
        i = src.indexOf(expr, i + 1);
      }
    }
  });
});
