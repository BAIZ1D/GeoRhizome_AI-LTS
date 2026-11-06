import { useCallback, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import Workspace from "@/models/workspace";
import showToast from "@/utils/toast";
import useUser from "@/hooks/useUser";

const POLL_MS = 1500;
const CHANGED_EVENT = "ghSparseStatusChanged";

export function errorKeyFor(errorCode) {
  switch (errorCode) {
    case "SPARSE_E_UNAVAILABLE":
    case "SPARSE_E_DEGRADED":
      return "sparseIndex.rebuild.errorUnavailable";
    case "SPARSE_E_TOO_LARGE":
      return "sparseIndex.rebuild.errorTooLarge";
    default:
      return "sparseIndex.rebuild.errorGeneric";
  }
}

const EMPTY = {
  sparseStatus: null,
  total: 0,
  withSparse: 0,
  effectiveHybrid: false,
  job: { state: "idle" },
};

export default function useSparseStatus(slug) {
  const { t } = useTranslation();
  const { user } = useUser();
  const isAdmin = !user || user.role !== "default";
  const [data, setData] = useState(EMPTY);
  const [loaded, setLoaded] = useState(false);
  const wasRunning = useRef(false);
  const startedHere = useRef(false);
  const mounted = useRef(true);

  const refetch = useCallback(async () => {
    if (!slug) return null;
    const next = await Workspace.sparseStatus(slug);
    if (!mounted.current) return null;
    if (next) {
      setData({ ...EMPTY, ...next, job: next.job ?? { state: "idle" } });
    }
    setLoaded(true);
    return next;
  }, [slug]);

  useEffect(() => {
    mounted.current = true;
    wasRunning.current = false;
    startedHere.current = false;
    setData(EMPTY);
    setLoaded(false);
    refetch();
    return () => {
      mounted.current = false;
    };
  }, [slug, refetch]);

  useEffect(() => {
    const onChanged = (e) => {
      if (e?.detail?.slug === slug) refetch();
    };
    window.addEventListener(CHANGED_EVENT, onChanged);
    return () => window.removeEventListener(CHANGED_EVENT, onChanged);
  }, [slug, refetch]);

  const jobState = data.job?.state;
  useEffect(() => {
    if (jobState === "running") {
      wasRunning.current = true;
      const id = setInterval(refetch, POLL_MS);
      return () => clearInterval(id);
    }
    if (wasRunning.current) {
      wasRunning.current = false;
      if (jobState === "completed" && startedHere.current) {
        showToast(t("sparseIndex.rebuild.success"), "success", { clear: true });
      }
      startedHere.current = false;
      window.dispatchEvent(
        new CustomEvent(CHANGED_EVENT, { detail: { slug } })
      );
    }
  }, [jobState, slug, refetch, t]);

  const start = useCallback(async () => {
    if (!slug) return;
    const res = await Workspace.rebuildSparse(slug);
    if (res.job) {
      // 200 re-attach and 409 busy both land here with a running job.
      startedHere.current = res.job.state === "running" || res.ok;
      setData((prev) => ({ ...prev, job: res.job }));
      if (res.job.state !== "running") await refetch();
      return;
    }
    if (res.status === 409) {
      await refetch();
      return;
    }
    await refetch();
  }, [slug, refetch]);

  return { ...data, loaded, isAdmin, start, refetch };
}
