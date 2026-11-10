import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { CheckCircle, Warning } from "@phosphor-icons/react";
import KnowledgeSyncModel from "@/models/knowledgeSync";
import { formatKsError } from "@/utils/knowledgeSyncErrors";
import { humanFileSize } from "@/utils/numbers";
import SparseAdvisory, {
  SparseResultAdvisory,
} from "@/components/KnowledgeSync/SparseAdvisory";

const BTN =
  "px-4 py-2 rounded-lg text-sm font-semibold text-white bg-theme-button-primary disabled:opacity-50 disabled:cursor-not-allowed";

/**
 * Local archive export + import (preview, then Confirm or Discard).
 * Export is shown only when `admin` (true for everyone in single-user mode).
 * Import is ungated in the UI; the backend enforces access and passphrase.
 */
export default function LocalArchivePanel({ slug, admin, onImported }) {
  const { t } = useTranslation();
  const [exporting, setExporting] = useState(false);
  const [exported, setExported] = useState(null);
  const [archiveName, setArchiveName] = useState("");
  const [preview, setPreview] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [done, setDone] = useState(false);
  const [importResult, setImportResult] = useState(null);
  const [exportSparse, setExportSparse] = useState(null);
  // Passphrase lives in component state only (never storage/URL/console).
  const [passphrase, setPassphrase] = useState("");
  const [allowUnsynced, setAllowUnsynced] = useState(false);
  const [savedPassphrase, setSavedPassphrase] = useState(false);

  useEffect(() => {
    let alive = true;
    KnowledgeSyncModel.status().then((res) => {
      if (!alive) return;
      setSavedPassphrase(res.ok && res.data?.passphrase?.configured === true);
    });
    return () => {
      alive = false;
      setPassphrase("");
    };
  }, []);

  const showError = (err) =>
    setError(formatKsError(t, { code: err?.code || "KS_E_UNKNOWN" }));

  async function doExport() {
    setExporting(true);
    setError(null);
    setDone(false);
    setExportSparse(null);
    const res = await KnowledgeSyncModel.exportArchive(slug);
    setExporting(false);
    if (!res.ok) return showError(res.error);
    const a = res.data?.archive || {};
    setExported(a);
    setExportSparse(res.data?.sparse || null);
    if (a.name) setArchiveName(a.name);
  }

  async function doPreview() {
    const name = archiveName.trim();
    setError(null);
    setDone(false);
    setImportResult(null);
    if (!name || name.includes("/") || name.includes("\\")) {
      setError(t("knowledgeSync.localArchive.invalidName"));
      return;
    }
    setBusy(true);
    setAllowUnsynced(false);
    const res = await KnowledgeSyncModel.importPreview(name, passphrase);
    setBusy(false);
    if (!res.ok) return showError(res.error);
    setPreview(res.data);
  }

  async function doConfirm() {
    if (!preview) return;
    setBusy(true);
    setError(null);
    const res = await KnowledgeSyncModel.importConfirm(preview.previewId, {
      allowUnsynced: needsUnsynced && allowUnsynced,
      passphrase,
    });
    setBusy(false);
    if (!res.ok) return showError(res.error);
    setPreview(null);
    setPassphrase("");
    setAllowUnsynced(false);
    setImportResult(res.data || null);
    setDone(true);
    onImported?.();
  }

  async function doDiscard() {
    if (!preview) return;
    const id = preview.previewId;
    setPreview(null);
    setPassphrase("");
    setAllowUnsynced(false);
    setError(null);
    await KnowledgeSyncModel.importDiscard(id);
  }

  const compat = preview?.compatibility;
  const reasons = compat?.reasons || [];
  const blocking = preview?.blocking || [];
  const needsUnsynced = blocking.includes("KS_E_TARGET_UNSYNCED");
  const blockingOther = blocking.filter((c) => c !== "KS_E_TARGET_UNSYNCED");
  const blocked =
    !!preview &&
    (compat?.ok === false ||
      blockingOther.length > 0 ||
      (needsUnsynced && !allowUnsynced));
  const hardBlocked =
    !!preview && (compat?.ok === false || blockingOther.length > 0);
  const localOnly = preview?.localOnlyDocs || [];
  const firstCode = reasons[0]?.code || blockingOther[0];
  const sizeVal = preview?.archiveBytes ?? preview?.sizeBytes;

  return (
    <div className="rounded-lg border border-theme-border p-4 flex flex-col gap-y-4">
      <div className="flex flex-col gap-y-1">
        <h3 className="text-base font-semibold text-white">
          {t("knowledgeSync.localArchive.title")}
        </h3>
        <p className="text-xs text-theme-text-secondary">
          {t("knowledgeSync.localArchive.description")}
        </p>
      </div>

      {admin && (
        <div className="flex flex-col gap-y-2">
          <div>
            <button
              type="button"
              disabled={exporting || busy}
              onClick={doExport}
              className={BTN}
            >
              {exporting
                ? t("knowledgeSync.localArchive.exporting")
                : t("knowledgeSync.localArchive.exportButton")}
            </button>
          </div>
          {exported && (
            <p className="text-xs text-white">
              {t("knowledgeSync.localArchive.exportDone", {
                name: exported.name,
                version: exported.versionId,
                size: humanFileSize(exported.bytes),
              })}
            </p>
          )}
          {exported && exportSparse?.state === "ready" && (
            <p className="text-xs font-normal text-white">
              {t("knowledgeSync.sparse.exportIncluded", {
                rowCount: exportSparse.rowCount,
              })}
            </p>
          )}
          {exported && exportSparse?.state === "needs_rebuild" && (
            <p className="text-xs font-normal text-white">
              {t("knowledgeSync.sparse.exportNeedsRebuild")}
            </p>
          )}
        </div>
      )}

      <div className="flex flex-col gap-y-2">
        <label
          htmlFor="ks-archive-name"
          className="text-xs text-theme-text-secondary"
        >
          {t("knowledgeSync.localArchive.archiveNameLabel")}
        </label>
        <input
          id="ks-archive-name"
          type="text"
          value={archiveName}
          onChange={(e) => {
            setArchiveName(e.target.value);
            setPassphrase("");
            setAllowUnsynced(false);
          }}
          placeholder={t("knowledgeSync.localArchive.archiveNamePlaceholder")}
          autoComplete="off"
          className="w-full bg-theme-settings-input-bg text-white text-sm rounded-lg p-2 border border-theme-border"
        />
        <label
          htmlFor="ks-archive-passphrase"
          className="text-xs text-theme-text-secondary"
        >
          {t("knowledgeSync.localArchive.passphraseLabel")}
        </label>
        <input
          id="ks-archive-passphrase"
          type="password"
          value={passphrase}
          onChange={(e) => setPassphrase(e.target.value)}
          placeholder={t("knowledgeSync.localArchive.passphrasePlaceholder")}
          autoComplete="off"
          aria-describedby="ks-archive-passphrase-hint"
          className="w-full bg-theme-settings-input-bg text-white text-sm rounded-lg p-2 border border-theme-border"
        />
        <p
          id="ks-archive-passphrase-hint"
          className="text-xs text-theme-text-secondary"
        >
          {savedPassphrase
            ? t("knowledgeSync.localArchive.passphraseHintSaved")
            : t("knowledgeSync.localArchive.passphraseHintNone")}{" "}
          {t("knowledgeSync.localArchive.passphraseNote")}
        </p>
        <div>
          <button
            type="button"
            disabled={busy || exporting || !archiveName.trim()}
            onClick={doPreview}
            className={BTN}
          >
            {busy && !preview
              ? t("knowledgeSync.localArchive.previewing")
              : t("knowledgeSync.localArchive.previewButton")}
          </button>
        </div>
      </div>

      {preview && (
        <div className="rounded-lg border border-theme-border p-4 flex flex-col gap-y-2 text-sm text-white">
          <h4 className="font-semibold">
            {t("knowledgeSync.localArchive.previewTitle")}
          </h4>
          {Number.isFinite(preview.versionId) && (
            <p>
              {t("knowledgeSync.localArchive.previewVersion")}:{" "}
              {preview.versionId}
            </p>
          )}
          {Number.isFinite(preview.docCount) && (
            <p>
              {t("knowledgeSync.localArchive.previewDocs")}: {preview.docCount}
            </p>
          )}
          {Number.isFinite(sizeVal) && (
            <p>
              {t("knowledgeSync.localArchive.previewSize")}:{" "}
              {humanFileSize(sizeVal)}
            </p>
          )}
          <p className="flex items-center gap-x-2">
            {blocked ? (
              <Warning size={16} weight="fill" className="text-red-400" />
            ) : (
              <CheckCircle size={16} weight="fill" className="text-green-400" />
            )}
            <span>
              {blocked
                ? t("knowledgeSync.localArchive.previewIncompatible")
                : t("knowledgeSync.localArchive.previewCompatible")}
            </span>
          </p>
          <SparseAdvisory mode="preview" sparse={preview.sparse} />
          {needsUnsynced && (
            <div className="flex flex-col gap-y-2">
              <p id="ks-unsynced-warning" className="text-xs text-red-400">
                {t("knowledgeSync.localArchive.unsyncedWarning")}
              </p>
              <label className="flex items-start gap-x-2 text-sm text-white">
                <input
                  type="checkbox"
                  checked={allowUnsynced}
                  disabled={busy}
                  onChange={(e) => setAllowUnsynced(e.target.checked)}
                  aria-describedby="ks-unsynced-warning"
                  className="mt-1"
                />
                <span>{t("knowledgeSync.localArchive.unsyncedLabel")}</span>
              </label>
            </div>
          )}
          {hardBlocked && (
            <p className="text-xs text-red-400">
              {t("knowledgeSync.localArchive.previewBlocking")}
              {firstCode ? `: ${formatKsError(t, { code: firstCode })}` : ""}
            </p>
          )}
          {localOnly.length > 0 && (
            <details className="text-xs text-theme-text-secondary">
              <summary>
                {t("knowledgeSync.localArchive.previewLocalOnly", {
                  count: localOnly.length,
                })}
              </summary>
              <ul className="max-h-40 overflow-y-auto mt-2">
                {localOnly.map((d) => (
                  <li key={d.docId || d.docpath}>{d.filename || d.docpath}</li>
                ))}
              </ul>
            </details>
          )}
          <div className="flex gap-x-2 mt-2">
            <button
              type="button"
              disabled={busy || blocked}
              onClick={doConfirm}
              className={BTN}
            >
              {busy
                ? t("knowledgeSync.localArchive.confirming")
                : t("knowledgeSync.localArchive.confirmButton")}
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={doDiscard}
              className="px-4 py-2 text-sm font-semibold text-theme-text-secondary hover:text-white disabled:opacity-50"
            >
              {t("knowledgeSync.localArchive.discardButton")}
            </button>
          </div>
        </div>
      )}

      {done && (
        <p className="text-xs text-green-400">
          {t("knowledgeSync.localArchive.importDone")}
        </p>
      )}
      {done && importResult?.sparse && (
        <SparseResultAdvisory
          sparse={importResult.sparse}
          slug={importResult.slug}
        />
      )}
      {error && (
        <p role="alert" className="text-xs text-red-400">
          {error}
        </p>
      )}
    </div>
  );
}
