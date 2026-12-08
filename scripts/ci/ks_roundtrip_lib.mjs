// Pure helpers for the Knowledge Sync GitHub round trip (phase 19). Node 18 built-ins only.
import { assertGrounded } from "./e2e_lib.mjs";

/** Shipped catalog prefix; CI names must never overlap it in either direction. */
export const PROD_CATALOG_PREFIX = "ks-catalog-";
const WS_TAG_RE = /^ks-[0-9a-f]{8}-v\d+$/;
const RID_RE = /^[0-9a-f]{8}$/;

/** Per-run CI names from GITHUB_RUN_ID / GITHUB_RUN_ATTEMPT (digits only). */
export function ciNames({ runId, attempt }) {
  const id = String(runId ?? "");
  const at = String(attempt ?? "");
  if (!/^\d{1,20}$/.test(id) || !/^\d{1,4}$/.test(at))
    throw new Error("run id / attempt must be digits");
  const base = `ks-ci-${id}-${at}`;
  const n = {
    workspaceName: base,
    catalogPrefix: `${base}-catalog-`,
    catalogReleaseTag: `${base}-catalog-0001`,
    probeTag: `${base}-probe`,
  };
  if (
    n.catalogPrefix.startsWith(PROD_CATALOG_PREFIX) ||
    PROD_CATALOG_PREFIX.startsWith(n.catalogPrefix) ||
    WS_TAG_RE.test(n.catalogReleaseTag)
  )
    throw new Error("CI names overlap production tag shapes");
  return n;
}

const isCi = (tag, { names, rid }) =>
  tag.startsWith(names.catalogPrefix) ||
  tag === names.probeTag ||
  (typeof rid === "string" &&
    RID_RE.test(rid) &&
    new RegExp(`^ks-${rid}-v\\d+$`).test(tag));

/** Releases this run owns (CI catalog prefix, probe tag, this run's workspace rid). */
export function selectCiReleases(releases, ctx) {
  return (releases || []).filter(
    (r) =>
      !String(r.tag_name).startsWith(PROD_CATALOG_PREFIX) &&
      isCi(String(r.tag_name), ctx)
  );
}

/** Fingerprint of every release the run does NOT own; must be identical before/after. */
export function prodSnapshot(releases, ctx) {
  return (releases || [])
    .filter((r) => !selectCiReleases([r], ctx).length)
    .map((r) => ({
      tag: String(r.tag_name),
      id: r.id,
      draft: !!r.draft,
      assets: (r.assets || [])
        .map((a) => ({ name: a.name, size: a.size, updated_at: a.updated_at }))
        .sort((a, b) => a.name.localeCompare(b.name)),
    }))
    .sort((a, b) => a.tag.localeCompare(b.tag));
}

function metaTitle(d) {
  let m = d?.metadata;
  if (typeof m === "string") {
    try {
      m = JSON.parse(m);
    } catch {
      m = null;
    }
  }
  return m?.title ?? d?.title ?? d?.filename ?? null;
}

/** Sorted document titles of a workspace from GET /api/workspace/:slug. */
export function docTitles(ws) {
  return (ws?.documents || [])
    .map(metaTitle)
    .filter((t) => typeof t === "string")
    .sort();
}

/** Sorted unique source titles from the closing stream-chat chunk. */
export function sourceTitles(chunks) {
  const closing = (chunks || []).filter((c) => c && c.close === true).pop();
  return [...new Set((closing?.sources || []).map((s) => s?.title).filter(Boolean))].sort();
}

/** Sorted source texts from the closing chunk (the retrieved context itself). */
export function sourceTexts(chunks) {
  const closing = (chunks || []).filter((c) => c && c.close === true).pop();
  return (closing?.sources || []).map((s) => String(s?.text ?? "")).sort();
}

/** Baseline vs restored workspace: docs, vector count, grounded chat with matching sources. */
export function compareRoundtrip(base, after, manifest) {
  const reasons = [];
  if (!base.docTitles.length || !(base.vectorCount > 0))
    reasons.push("baseline empty (no documents or vector count 0)");
  if (JSON.stringify(base.docTitles) !== JSON.stringify(after.docTitles))
    reasons.push(
      `documents differ: ${JSON.stringify(base.docTitles)} vs ${JSON.stringify(after.docTitles)}`
    );
  if (after.vectorCount !== base.vectorCount || !(after.vectorCount > 0))
    reasons.push(`vector count differs: ${base.vectorCount} vs ${after.vectorCount}`);
  const g = assertGrounded({ chunks: after.chunks, manifest });
  if (!g.ok) reasons.push(`chat not grounded: ${g.reasons.join(", ")}`);
  const bs = sourceTitles(base.chunks);
  const as = sourceTitles(after.chunks);
  if (JSON.stringify(bs) !== JSON.stringify(as) || !as.every((t) => after.docTitles.includes(t)))
    reasons.push(`sources differ: ${JSON.stringify(bs)} vs ${JSON.stringify(as)}`);
  if (JSON.stringify(sourceTexts(base.chunks)) !== JSON.stringify(sourceTexts(after.chunks)))
    reasons.push("source texts differ (retrieved context not identical)");
  return { ok: reasons.length === 0, reasons, grounded: g };
}
