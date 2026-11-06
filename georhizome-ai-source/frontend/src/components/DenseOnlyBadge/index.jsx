import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Tooltip } from "react-tooltip";
import { Warning } from "@phosphor-icons/react";
import SparseProgressBar from "@/components/SparseProgressBar";

const PILL =
  "inline-flex items-center gap-x-1 px-2 py-1 rounded-full text-xs font-semibold bg-amber-500/15 border border-amber-400/40 text-amber-400 light:text-amber-800";

export default function DenseOnlyBadge({
  slug,
  data,
  isAdmin = false,
  variant = "full",
  onStart,
}) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);

  if (!data?.effectiveHybrid || data.sparseStatus === "ready") return null;
  if (!(data.total > 0)) return null;

  const running = data.job?.state === "running";
  const tipId = `sparse-badge-${slug}`;

  if (variant === "compact") {
    const copy = !isAdmin
      ? t("sparseIndex.badge.tooltipNonAdmin")
      : data.sparseStatus === "partial"
        ? t("sparseIndex.badge.tooltipPartial", {
            withSparse: data.withSparse,
            total: data.total,
          })
        : t("sparseIndex.badge.tooltipMissing", { total: data.total });
    return (
      <>
        <button
          type="button"
          data-tooltip-id={tipId}
          aria-label={t("sparseIndex.badge.aria")}
          onClick={(e) => e.stopPropagation()}
          className="flex items-center justify-center h-4 w-4 rounded-full bg-amber-500/15 border border-amber-400/40 text-amber-400 light:text-amber-800 shrink-0"
        >
          <Warning size={12} weight="fill" aria-hidden="true" />
        </button>
        <Tooltip
          id={tipId}
          clickable
          openOnClick
          isOpen={open}
          setIsOpen={setOpen}
          globalCloseEvents={{ escape: true, clickOutsideAnchor: true }}
          place="right"
          className="!bg-zinc-900 !text-white light:!bg-white light:!text-black !opacity-100 !rounded-lg !p-3 !max-w-xs !z-99"
        >
          <div className="flex flex-col gap-y-2">
            <p className="text-xs leading-relaxed">{copy}</p>
            {isAdmin && !running ? (
              <button
                type="button"
                className="text-xs px-2 py-1 bg-theme-button-primary rounded-md self-start"
                onClick={(e) => {
                  e.stopPropagation();
                  setOpen(false);
                  onStart?.();
                }}
              >
                {t("sparseIndex.badge.rebuildShort")}
              </button>
            ) : null}
          </div>
        </Tooltip>
      </>
    );
  }

  return (
    <div className="flex items-center gap-x-2">
      <span className={PILL}>{t("sparseIndex.badge.label")}</span>
      {isAdmin && !running ? (
        <button
          type="button"
          className="text-xs px-2 py-1 bg-theme-button-primary rounded-md"
          onClick={() => onStart?.()}
        >
          {t("sparseIndex.rebuild.cta")}
        </button>
      ) : null}
      {running ? (
        <div className="flex flex-col gap-y-1 w-48">
          <span className="text-xs font-semibold">
            {t("sparseIndex.rebuild.running")}
          </span>
          <SparseProgressBar
            stage="sparse"
            current={data.job?.current ?? 0}
            total={data.job?.total ?? data.total}
            label={t("sparseIndex.rebuild.sparseProgress", {
              current: data.job?.current ?? 0,
              total: data.job?.total ?? data.total,
            })}
          />
        </div>
      ) : null}
    </div>
  );
}
