import React, { useState, useEffect, useRef, memo } from "react";
import truncate from "truncate";
import { XCircle, FileText, Cpu, Check } from "@phosphor-icons/react";
import Workspace from "../../../../../../models/workspace";
import { humanFileSize, milliToHms } from "../../../../../../utils/numbers";
import { useTranslation } from "react-i18next";
import SparseProgressBar from "../../../../../SparseProgressBar";

const STAGES = ["convert", "dense", "sparse"];

function FileUploadProgressComponent({
  slug,
  uuid,
  file,
  setFiles,
  rejected = false,
  reason = null,
  onUploadSuccess,
  onUploadError,
  setLoading,
  setLoadingMessage,
}) {
  const [timerMs, setTimerMs] = useState(10);
  const [stage, setStage] = useState("convert"); // convert -> dense -> sparse -> complete | failed
  const [counts, setCounts] = useState({ current: 0, total: 0 });
  const [error, setError] = useState("");
  const [isFadingOut, setIsFadingOut] = useState(false);
  const [ocrMessage, setOcrMessage] = useState("");
  const { t } = useTranslation();
  const isPdf = /\.pdf$/i.test(file?.name || "");

  const terminalRef = useRef(false);
  const timersRef = useRef({
    tick: null,
    poll: null,
    fade: null,
    remove: null,
  });

  const clearTimers = () => {
    clearInterval(timersRef.current.tick);
    clearInterval(timersRef.current.poll);
  };

  const beginFadeOut = () => {
    setIsFadingOut(false);
    setFiles((prev) => prev.filter((item) => item.uid !== uuid));
  };

  const errorFor = (code) => {
    switch (code) {
      case "SPARSE_E_TOO_LARGE":
        return t("upload.progress.errorTooLarge");
      case "UPLOAD_E_PROCESSING":
        return t("upload.progress.errorProcessing");
      case "UPLOAD_E_EMBED":
        return t("upload.progress.errorEmbed");
      case "SPARSE_E_UNAVAILABLE":
      case "SPARSE_E_DEGRADED":
      default:
        return t("upload.progress.errorSparseDown");
    }
  };

  useEffect(() => {
    const timers = timersRef.current;

    const fail = (code) => {
      terminalRef.current = true;
      clearTimers();
      const message = errorFor(code);
      setError(message);
      setStage("failed");
      setLoading(false);
      setLoadingMessage("");
      onUploadError(message);
    };

    async function uploadFile() {
      setLoading(true);
      setStage("convert");
      setLoadingMessage(t("upload.progress.convert"));
      const start = Number(new Date());

      timers.tick = setInterval(() => {
        setTimerMs(Number(new Date()) - start);
      }, 200);

      const API_BASE = import.meta.env.VITE_API_BASE || "/api";
      timers.poll = setInterval(async () => {
        try {
          const res = await fetch(
            `${API_BASE}/workspace/${slug}/upload-progress?filename=${encodeURIComponent(file.name)}`,
            {
              headers: {
                Authorization: `Bearer ${window.localStorage.getItem("anythingllm_authToken")}`,
              },
            }
          );
          if (!res.ok || terminalRef.current) return;
          const data = await res.json();
          if (terminalRef.current) return;
          // Completion/failure is decided only by the POST response.
          const next = ["convert", "dense", "sparse"].includes(data.stage)
            ? data.stage
            : data.stage === "complete" || data.stage === "failed"
              ? null
              : "convert";
          if (next) {
            setStage(next);
            setCounts({
              current: Number(data.current) || 0,
              total: Number(data.total) || 0,
            });
            setLoadingMessage(
              t(
                `upload.progress.${next}`,
                Number(data.total)
                  ? {
                      current: Number(data.current) || 0,
                      total: Number(data.total),
                    }
                  : undefined
              )
            );
          }
          if (next === "convert" && data.message) {
            const parseMatch = data.message.match(
              /Parsing page (\d+) of (\d+)\.\.\. \(Tesseract OCR\)/
            );
            setOcrMessage(
              parseMatch
                ? t("upload.progress.parsing", {
                    current: parseMatch[1],
                    total: parseMatch[2],
                  })
                : ""
            );
          }
        } catch {}
      }, 1500);

      const formData = new FormData();
      formData.append("file", file, file.name);

      try {
        const { response, data } = await Workspace.uploadAndEmbedFile(
          slug,
          formData
        );
        if (terminalRef.current) return;
        if (response.ok && data?.success === true) {
          terminalRef.current = true;
          clearTimers();
          setStage("complete");
          setLoading(false);
          setLoadingMessage("");
          onUploadSuccess();
          window.dispatchEvent(
            new CustomEvent("ghSparseStatusChanged", { detail: { slug } })
          );
          timers.fade = setTimeout(() => {
            setIsFadingOut(true);
            timers.remove = setTimeout(beginFadeOut, 300);
          }, 5000);
        } else {
          fail(data?.error);
        }
      } catch {
        if (!terminalRef.current) fail(null);
      }
    }

    !!file && !rejected && uploadFile();

    return () => {
      clearTimers();
      clearTimeout(timers.fade);
      clearTimeout(timers.remove);
    };
  }, []);

  if (rejected) {
    return (
      <div
        className={`${
          isFadingOut ? "file-upload-fadeout" : "file-upload"
        } h-16 px-3 py-2 flex items-center gap-x-4 rounded-xl bg-error/40 light:bg-error/30 light:border-solid light:border-error/40 border border-transparent`}
      >
        <div className="w-6 h-6 flex-shrink-0">
          <XCircle
            color="var(--theme-bg-primary)"
            className="w-6 h-6 stroke-white bg-error rounded-full p-1 w-full h-full"
          />
        </div>
        <div className="flex flex-col">
          <p className="text-white light:text-red-600 text-xs font-semibold">
            {truncate(file.name, 30)}
          </p>
          <p className="text-red-100 light:text-red-600 text-xs font-semibold">
            {reason || t("upload.progress.errorEmbed")}
          </p>
        </div>
      </div>
    );
  }

  if (stage === "failed") {
    return (
      <div
        className={`${
          isFadingOut ? "file-upload-fadeout" : "file-upload"
        } h-16 px-3 py-2 flex items-center gap-x-4 rounded-xl bg-error/40 light:bg-error/30 light:border-solid light:border-error/40 border border-transparent`}
      >
        <div className="w-6 h-6 flex-shrink-0">
          <XCircle
            color="var(--theme-bg-primary)"
            className="w-6 h-6 stroke-white bg-error rounded-full p-1 w-full h-full"
          />
        </div>
        <div className="flex flex-col">
          <p className="text-white light:text-red-600 text-xs font-semibold">
            {truncate(file.name, 30)}
          </p>
          <p className="text-red-100 light:text-red-600 text-xs font-semibold">
            {error}
          </p>
        </div>
      </div>
    );
  }

  return (
    <div
      className={`${
        isFadingOut ? "file-upload-fadeout" : "file-upload"
      } flex flex-col p-3 rounded-xl bg-zinc-900/90 light:bg-white border border-white/15 light:border-gray-300 shadow-lg gap-y-2`}
    >
      <div className="flex items-center justify-between gap-x-3">
        <div className="flex items-center gap-x-2">
          {stage === "convert" && (
            <div className="p-1 rounded-md bg-blue-500/20 text-blue-400 animate-pulse">
              <FileText className="w-4 h-4" />
            </div>
          )}
          {(stage === "dense" || stage === "sparse") && (
            <div
              className={`p-1 rounded-md animate-pulse ${
                stage === "dense"
                  ? "bg-emerald-500/20 text-emerald-400"
                  : "bg-violet-500/20 text-violet-400"
              }`}
            >
              <Cpu className="w-4 h-4" />
            </div>
          )}
          {stage === "complete" && (
            <div className="p-1 rounded-md bg-green-500/20 text-green-400">
              <Check className="w-4 h-4" />
            </div>
          )}

          <span className="text-white light:text-gray-900 text-xs font-semibold">
            {truncate(file.name, 28)}
          </span>
        </div>

        <span className="text-white/60 light:text-gray-500 text-xs font-mono">
          {milliToHms(timerMs)}
        </span>
      </div>

      {/* Per-stage bars: completed stages static, only the active stage animates */}
      <div className="flex flex-col gap-y-1">
        {STAGES.filter((s) => s !== "convert" || isPdf).map((s) => {
          const done =
            stage === "complete" || STAGES.indexOf(s) < STAGES.indexOf(stage);
          const active = s === stage;
          return (
            <SparseProgressBar
              key={s}
              stage={done ? "complete" : s}
              current={active ? counts.current : 0}
              total={active ? counts.total : 0}
            />
          );
        })}
      </div>

      <div className="flex items-center justify-between text-xs font-semibold">
        <span className="text-white/80 light:text-gray-700 flex items-center gap-x-1">
          {stage === "convert" && (
            <span className="text-blue-400 font-semibold">
              {ocrMessage || t("upload.progress.convert")}
            </span>
          )}
          {(stage === "dense" || stage === "sparse") && (
            <span
              className={`font-semibold ${
                stage === "dense" ? "text-emerald-400" : "text-violet-400"
              }`}
            >
              {t(`upload.progress.${stage}`, {
                current: counts.current,
                total: counts.total,
              })}
            </span>
          )}
          {stage === "complete" && (
            <span className="text-green-400 font-semibold">
              {t("upload.progress.complete")}
            </span>
          )}
        </span>

        <span className="text-white/60 light:text-gray-500 text-xs">
          {humanFileSize(file.size)}
        </span>
      </div>
    </div>
  );
}

export default memo(FileUploadProgressComponent);
