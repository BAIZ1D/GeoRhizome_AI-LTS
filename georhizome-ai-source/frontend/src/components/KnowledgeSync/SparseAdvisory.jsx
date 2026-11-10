import { useEffect, useId, useState } from "react";
import { useTranslation } from "react-i18next";
import { CheckCircle, Warning } from "@phosphor-icons/react";
import useSparseStatus, { errorKeyFor } from "@/hooks/useSparseStatus";

const REASONS = ["v1_archive", "build_mismatch", "mixed", "unknown", "partial"];

/**
 * Sparse index advisory (D-09/D-10). Preview mode never shows a rebuild
 * button; result mode (after import) shows the Phase 13 rebuild CTA when
 * allowed, otherwise a hint. Never gates import (not used in blocked/disabled).
 */
export default function SparseAdvisory({
  sparse,
  mode = "preview",
  canRebuild = false,
  rebuilding = false,
  onRebuild,
  rebuildErrorKey = null,
}) {
  const { t } = useTranslation();
  const reasonId = useId();
  if (!sparse) return null;

  if (sparse.state === "ready") {
    if (mode !== "preview") return null;
    return (
      <p
        role="status"
        aria-live="polite"
        className="flex items-center gap-x-2 text-sm text-white"
      >
        <CheckCircle size={16} weight="fill" className="text-green-400" />
        <span>
          {t("knowledgeSync.sparse.readyLine", { rowCount: sparse.rowCount })}
        </span>
      </p>
    );
  }
  if (sparse.state !== "needs_rebuild") return null;

  let reason = sparse.reason;
  if (!REASONS.includes(reason)) {
    console.warn("[KnowledgeSync] unknown sparse reason", reason);
    reason = "unknown";
  }

  return (
    <div
      role="status"
      aria-live="polite"
      className="rounded-lg border border-amber-400/40 bg-amber-500/15 p-4 flex flex-col gap-y-2 text-sm text-white light:text-amber-800"
    >
      <div className="flex items-center gap-x-2">
        <Warning size={16} weight="fill" className="text-amber-400" />
        <span className="text-sm font-semibold">
          {t("knowledgeSync.sparse.title")}
        </span>
      </div>
      <p id={reasonId} className="text-sm leading-relaxed">
        {t(`knowledgeSync.sparse.reason.${reason}`, {
          rowsWithSparse: sparse.rowsWithSparse,
          rowCount: sparse.rowCount,
        })}
      </p>
      {mode === "result" && rebuildErrorKey && (
        <p className="text-xs text-red-400">{t(rebuildErrorKey)}</p>
      )}
      {mode === "result" &&
        (canRebuild ? (
          <div>
            <button
              type="button"
              disabled={rebuilding}
              aria-describedby={reasonId}
              onClick={() => onRebuild?.()}
              className={`px-4 py-2 text-sm font-semibold text-white rounded-lg bg-theme-button-primary ${
                rebuilding ? "opacity-50 cursor-not-allowed" : ""
              }`}
            >
              {rebuilding
                ? t("sparseIndex.rebuild.running")
                : t("sparseIndex.rebuild.cta")}
            </button>
          </div>
        ) : (
          <p className="text-xs">{t("knowledgeSync.sparse.nonAdminHint")}</p>
        ))}
    </div>
  );
}

/**
 * Result-mode advisory. Mounts useSparseStatus only when rendered so lists
 * never fetch sparse status eagerly.
 */
export function SparseResultAdvisory({ sparse, slug }) {
  const { t } = useTranslation();
  const status = useSparseStatus(slug);
  const jobState = status.job?.state;
  const [sawRunning, setSawRunning] = useState(false);
  useEffect(() => {
    if (jobState === "running") setSawRunning(true);
  }, [jobState]);
  if (sparse?.state !== "needs_rebuild") return null;
  const completed = sawRunning && jobState === "completed";
  if (completed) {
    return (
      <p
        role="status"
        aria-live="polite"
        className="flex items-center gap-x-2 text-sm text-white"
      >
        <CheckCircle size={16} weight="fill" className="text-green-400" />
        <span>{t("sparseIndex.rebuild.success")}</span>
      </p>
    );
  }
  return (
    <SparseAdvisory
      mode="result"
      sparse={sparse}
      canRebuild={status.isAdmin}
      rebuilding={jobState === "running"}
      onRebuild={status.start}
      rebuildErrorKey={
        jobState === "failed" ? errorKeyFor(status.job?.errorCode) : null
      }
    />
  );
}
