const FILL = {
  sparse: "bg-violet-500",
  dense: "bg-gradient-to-r from-cyan-400 to-emerald-500",
  convert: "bg-gradient-to-r from-blue-500 via-indigo-500 to-purple-600",
  complete: "bg-emerald-500",
};

export default function SparseProgressBar({
  stage = "sparse",
  current = 0,
  total = 0,
  label = "",
}) {
  const max = Math.max(Number(total) || 0, 0);
  const now = Math.min(Math.max(Number(current) || 0, 0), max || Infinity);
  const pct =
    stage === "complete" ? 100 : max > 0 ? Math.round((now / max) * 100) : 0;
  const active = stage !== "complete";

  return (
    <div className="flex flex-col gap-y-1 w-full">
      {label ? (
        <p className="text-xs font-semibold text-theme-text-primary">{label}</p>
      ) : null}
      <div
        role="progressbar"
        aria-valuemin={0}
        aria-valuemax={max}
        aria-valuenow={stage === "complete" ? max : now}
        aria-label={label}
        className="h-2 rounded-full bg-zinc-800 light:bg-gray-200 overflow-hidden"
      >
        <div
          className={`h-full rounded-full transition-all duration-300 ${
            FILL[stage] ?? FILL.sparse
          } ${active ? "motion-safe:animate-pulse" : ""}`}
          style={{ width: `${pct}%` }}
        />
      </div>
    </div>
  );
}
