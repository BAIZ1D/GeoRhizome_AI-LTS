const fs = require("fs");
const path = require("path");
const crypto = require("crypto");
const { KnowledgeSyncError } = require("./errors");
const { getKnowledgeSyncConfig } = require("./config");
const paths = require("./paths");
const locks = require("./locks");
const swap = require("./swap");
const { assertWorkspaceAccess } = require("./access");
const journalLib = require("./journal");

const WorkspaceModel = () => require("../../models/workspace").Workspace;

const exists = (p) =>
  fs.promises.access(p).then(
    () => true,
    () => false
  );

async function readJson(file) {
  try {
    return JSON.parse(await fs.promises.readFile(file, "utf-8"));
  } catch {
    throw new KnowledgeSyncError("KS_E_NO_BACKUP", { phase: "backup" });
  }
}

/** One-step reversible rollback to the backup slot (D-04, IMP-08). */
async function rollbackWorkspace({
  slug,
  userId: _userId,
  user = null,
  multiUser = false,
  config,
} = {}) {
  const cfg = config || getKnowledgeSyncConfig();
  paths.assertSafeSlug(slug);
  const workspace = await WorkspaceModel().get({ slug });
  if (!workspace)
    throw new KnowledgeSyncError("KS_E_NOT_FOUND", { phase: "slug" });
  await assertWorkspaceAccess({ slug, user, multiUser });
  const bk = paths.backupRoot(slug);
  if (!(await exists(path.join(bk, "rows.json"))))
    throw new KnowledgeSyncError("KS_E_NO_BACKUP", { phase: "backup" });

  return locks.withWorkspaceLock(slug, "rollback", async () => {
    const rows = await readJson(path.join(bk, "rows.json"));
    if (!rows || !Array.isArray(rows.docs) || !Array.isArray(rows.vectors))
      throw new KnowledgeSyncError("KS_E_NO_BACKUP", { phase: "backup" });
    const oldMarker = (await exists(path.join(bk, "marker.json")))
      ? await readJson(path.join(bk, "marker.json"))
      : null;
    let oldBuild = null;
    try {
      const raw = JSON.parse(
        await fs.promises.readFile(path.join(bk, "sparse_build.json"), "utf-8")
      );
      const rec = require("./sparseBuild").sanitize(raw);
      // Only a well-formed "ready" record is trusted; anything else -> no record.
      oldBuild = rec && rec.state !== "unknown" ? rec : null;
    } catch {
      oldBuild = null;
    }
    const jobId = crypto.randomUUID();
    await fs.promises.mkdir(journalLib.jobDir(jobId), { recursive: true });
    const lance = path.join(bk, "lance");
    const docs = path.join(bk, "docs");
    const res = await swap.runSwap(
      {
        jobId,
        kind: "rollback",
        slug,
        workspaceId: workspace.id,
        createdWorkspaceId: null,
        source: {
          lance: (await exists(lance)) ? lance : null,
          docs: (await exists(docs)) ? docs : null,
          rows,
          marker: oldMarker
            ? { ...oldMarker, jobId, syncedAt: new Date().toISOString() }
            : null,
          sparseBuild: oldBuild,
        },
      },
      { config: cfg }
    );
    return {
      slug,
      restoredVersionId: oldMarker ? oldMarker.versionId ?? null : null,
      finalizePending: !!(res && res.finalizePending),
    };
  });
}

module.exports = { rollbackWorkspace };
