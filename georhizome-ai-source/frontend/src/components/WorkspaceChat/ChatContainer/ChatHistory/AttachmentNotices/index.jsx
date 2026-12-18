import { Warning } from "@phosphor-icons/react";
import { useTranslation } from "react-i18next";

// Only mapped codes are rendered (as plain text via i18n); unknown codes are ignored.
export const ATTACHMENT_NOTICE_KEYS = {
  ATTACHMENT_HEAD_ONLY: "chat.attachment.headOnly",
  ATTACHMENT_EMBED_UNAVAILABLE: "chat.attachment.embedUnavailable",
};

export default function AttachmentNotices({ notices = [] }) {
  const { t } = useTranslation();
  const keys = [
    ...new Set(
      (Array.isArray(notices) ? notices : [])
        .map((code) => ATTACHMENT_NOTICE_KEYS[code])
        .filter(Boolean)
    ),
  ];
  if (keys.length === 0) return null;
  return (
    <div className="flex flex-col gap-y-1 mb-2">
      {keys.map((key) => (
        <div
          key={key}
          className="flex items-start gap-x-2 rounded-lg border border-yellow-500/40 bg-yellow-500/10 px-3 py-2 text-xs text-theme-text-secondary"
        >
          <Warning className="h-4 w-4 mt-0.5 shrink-0 text-yellow-500" />
          <span>{t(key)}</span>
        </div>
      ))}
    </div>
  );
}
