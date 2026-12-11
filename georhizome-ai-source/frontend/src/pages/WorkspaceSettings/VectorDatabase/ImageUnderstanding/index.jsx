import { useState } from "react";
import { useTranslation } from "react-i18next";
import Toggle from "@/components/lib/Toggle";

// Per-workspace on/off for VLM image understanding at upload. Default ON:
// null/undefined follows the default. A hidden input submits "true"/"false"
// (an unchecked checkbox submits nothing).
export default function ImageUnderstanding({ workspace, setHasChanges }) {
  const { t } = useTranslation();
  const [enabled, setEnabled] = useState(
    workspace?.imageUnderstanding !== false
  );

  return (
    <div>
      <input
        type="hidden"
        name="imageUnderstanding"
        value={enabled ? "true" : "false"}
      />
      <Toggle
        size="md"
        variant="horizontal"
        enabled={enabled}
        onChange={(checked) => {
          setEnabled(checked);
          setHasChanges(true);
        }}
        label={t("imageUnderstanding.title")}
        description={t("imageUnderstanding.description")}
      />
    </div>
  );
}
