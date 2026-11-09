const { loadSparseConfig } = require("../sparse/config");

/**
 * Per-workspace sparse build record (Phase 14, D-01..D-03).
 * Stored in system_settings under `ks_sparse_build_<slug>` (never `ks_job_`).
 * Record: { modelId, revision, vocabSize, state: ready|mixed|unknown, updatedAt }.
 * Build identity comes only from encode response meta, never from config at
 * export time, and is never backfilled for legacy data (D-03).
 */
const STATES = new Set(["ready", "mixed", "unknown"]);

const buildLabel = (slug) => "ks_sparse_build_" + slug;
const db = () => require("../prisma");

const str = (v) => (typeof v === "string" && v.length > 0 ? v : null);
const int = (v) => (Number.isInteger(v) && v >= 0 ? v : null);

/** Normalises untrusted JSON into a record; malformed -> unknown, never ready. */
function sanitize(v) {
  if (!v || typeof v !== "object" || Array.isArray(v)) return null;
  const rec = {
    modelId: str(v.modelId),
    revision: str(v.revision),
    vocabSize: int(v.vocabSize),
    state: STATES.has(v.state) ? v.state : "unknown",
    updatedAt: typeof v.updatedAt === "string" ? v.updatedAt : null,
  };
  if (rec.state === "ready" && (!rec.modelId || rec.vocabSize === null)) {
    rec.state = "unknown";
  }
  return rec;
}

async function readBuild(slug, client) {
  const row = await (client || db()).system_settings.findFirst({
    where: { label: buildLabel(slug) },
  });
  if (!row || !row.value) return null;
  try {
    return sanitize(JSON.parse(row.value));
  } catch {
    return null;
  }
}

async function writeBuild(tx, slug, rec) {
  const label = buildLabel(slug);
  const value = JSON.stringify({
    modelId: rec.modelId ?? null,
    revision: rec.revision ?? null,
    vocabSize: rec.vocabSize ?? null,
    state: rec.state,
    updatedAt: new Date().toISOString(),
  });
  await tx.system_settings.upsert({
    where: { label },
    update: { value },
    create: { label, value },
  });
}

async function deleteBuild(tx, slug) {
  await tx.system_settings.deleteMany({ where: { label: buildLabel(slug) } });
}

/** Local configured identity, for LOCAL comparison on import only. */
function effectiveSparseBuild() {
  const cfg = loadSparseConfig();
  return {
    modelId: cfg.modelName ?? null,
    revision: cfg.revision ?? null,
  };
}

const validMeta = (m) =>
  !!m && typeof m === "object" && str(m.modelId) && int(m.vocabSize) !== null;

const sameBuild = (a, b) =>
  a.modelId === b.modelId &&
  (a.revision ?? null) === (b.revision ?? null) &&
  a.vocabSize === b.vocabSize;

const UNKNOWN = () => ({
  modelId: null,
  revision: null,
  vocabSize: null,
  state: "unknown",
});

/**
 * Next record after a write that produced `meta`.
 * @param {object|null} prior existing record
 * @param {{modelId,revision,vocabSize}|null} meta
 * @param {{hadSparseBefore:boolean}} opts
 */
function mergeEncodeMeta(prior, meta, { hadSparseBefore } = {}) {
  if (!hadSparseBefore) {
    if (!validMeta(meta)) return UNKNOWN();
    return {
      modelId: meta.modelId,
      revision: str(meta.revision),
      vocabSize: meta.vocabSize,
      state: "ready",
    };
  }
  if (!prior) return UNKNOWN();
  if (prior.state === "unknown") return { ...UNKNOWN() };
  if (prior.state === "mixed") return { ...prior, state: "mixed" };
  // prior ready
  if (validMeta(meta) && sameBuild(prior, meta)) return { ...prior };
  return { ...prior, state: "mixed" };
}

/**
 * Collapses the metas from one write's onMeta callbacks into one meta.
 * Returns {meta, mixed}: mixed true when metas disagree (or none valid).
 */
function mergeMetaSequence(metas) {
  const list = Array.isArray(metas) ? metas : [];
  if (list.length === 0) return { meta: null, mixed: false };
  const first = list[0];
  if (!validMeta(first)) return { meta: null, mixed: true };
  const mixed = list.some(
    (m) =>
      !validMeta(m) ||
      !sameBuild(
        { ...first, revision: str(first.revision) },
        { ...m, revision: str(m.revision) }
      )
  );
  return {
    meta: {
      modelId: first.modelId,
      revision: str(first.revision),
      vocabSize: first.vocabSize,
    },
    mixed,
  };
}

module.exports = {
  buildLabel,
  sanitize,
  readBuild,
  writeBuild,
  deleteBuild,
  mergeEncodeMeta,
  mergeMetaSequence,
  effectiveSparseBuild,
};
