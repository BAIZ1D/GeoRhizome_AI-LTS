import { useTranslation } from "react-i18next";
import { Check } from "@phosphor-icons/react";
import useSparseStatus, { errorKeyFor } from "@/hooks/useSparseStatus";
import SparseProgressBar from "@/components/SparseProgressBar";

const supportedVectorDBs = ["lancedb"];
const PILL_WARN =
  "inline-flex items-center gap-x-1 px-2 py-1 rounded-full text-xs font-semibold bg-amber-500/15 border border-amber-400/40 text-amber-400 light:text-amber-800";
const PILL_OK =
  "inline-flex items-center gap-x-1 px-2 py-1 rounded-full text-xs font-semibold bg-emerald-500/15 border border-emerald-400/40 text-emerald-400 light:text-emerald-800";

export default function SparseRebuild({ workspace }) {
  const { t } = useTranslation();
  const status = useSparseStatus(workspace?.slug);

  if (!workspace?.vectorDB || !supportedVectorDBs.includes(workspace.vectorDB))
    return null;
  if (!status.loaded) return null;

  const { job, total, withSparse, sparseStatus, isAdmin } = status;
  const running = job?.state === "running";
  const failed = job?.state === "failed";
  const interrupted = job?.state === "interrupted";
  const showProgress = running || failed || interrupted;
  const ready = sparseStatus === "ready";
  const statusKey = ["missing", "partial", "ready"].includes(sparseStatus)
    ? sparseStatus
    : "missing";
  const locations = Array.isArray(job?.detail?.locations)
    ? job.detail.locations
    : [];

  return (
    <div className="w-1/2 mt-8">
      <div className="rounded-lg border border-theme-border p-4 flex flex-col gap-y-4">
        <div className="flex flex-col gap-y-1">
          <h3 className="text-base font-semibold">
            {t("sparseIndex.rebuild.title")}
          </h3>
          <p className="text-sm leading-relaxed">
            {t("sparseIndex.rebuild.description")}
          </p>
        </div>

        {total > 0 ? (
          <div className="flex items-center gap-x-3">
            <span className={ready ? PILL_OK : PILL_WARN}>
              {t(`sparseIndex.status.${statusKey}`)}
            </span>
            <span className="text-sm">
              {t("sparseIndex.rebuild.counts", { withSparse, total })}
            </span>
          </div>
        ) : (
          <p className="text-sm">{t("sparseIndex.rebuild.empty")}</p>
        )}

        {isAdmin && total > 0 ? (
          <div>
            <button
              type="button"
              disabled={running}
              onClick={() => status.start()}
              className="text-sm px-4 py-2 bg-theme-button-primary rounded-lg disabled:opacity-60 disabled:cursor-not-allowed"
            >
              {running
                ? t("sparseIndex.rebuild.running")
                : t("sparseIndex.rebuild.cta")}
            </button>
          </div>
        ) : null}

        {showProgress ? (
          <div className="flex flex-col gap-y-2">
            <p className="text-xs flex items-center gap-x-1 text-theme-text-secondary">
              <Check size={12} aria-hidden="true" />
              {t("sparseIndex.rebuild.denseSkipped")}
            </p>
            <SparseProgressBar
              stage="sparse"
              current={job?.current ?? 0}
              total={job?.total ?? total}
              label={t("sparseIndex.rebuild.sparseProgress", {
                current: job?.current ?? 0,
                total: job?.total ?? total,
              })}
            />
          </div>
        ) : null}

        {failed ? (
          <div role="alert" className="flex flex-col gap-y-1">
            <p className="text-xs text-red-400">
              {t(errorKeyFor(job?.errorCode), { code: job?.errorCode ?? "" })}
            </p>
            {job?.errorCode === "SPARSE_E_TOO_LARGE" && isAdmin ? (
              <>
                {job?.oversized != null ? (
                  <p className="text-xs">
                    {t("sparseIndex.rebuild.oversizedCount", {
                      count: job.oversized,
                    })}
                  </p>
                ) : null}
                {locations.length > 0 ? (
                  <div className="text-xs">
                    <p>{t("sparseIndex.rebuild.oversizedLocations")}</p>
                    <ul className="max-h-32 overflow-y-auto list-disc pl-4">
                      {locations.map((loc, i) => (
                        <li key={`${loc}-${i}`} className="break-all">
                          {String(loc)}
                        </li>
                      ))}
                    </ul>
                  </div>
                ) : null}
              </>
            ) : null}
          </div>
        ) : null}

        {interrupted ? (
          <p role="alert" className="text-xs text-red-400">
            {t("sparseIndex.rebuild.interrupted")}
          </p>
        ) : null}
      </div>
    </div>
  );
}
