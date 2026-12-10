import { useState } from "react";
import { useTranslation } from "react-i18next";
import Toggle from "@/components/lib/Toggle";

const supportedVectorDBs = ["lancedb"];

// Per-workspace on/off: this toggle alone decides hybrid retrieval.
// A hidden input submits "true"/"false" (an unchecked checkbox submits nothing).
export default function HybridSearch({ workspace, setHasChanges }) {
  const { t } = useTranslation();
  const [enabled, setEnabled] = useState(workspace?.hybridSearch === true);
  if (!workspace?.vectorDB || !supportedVectorDBs.includes(workspace?.vectorDB))
    return null;

  return (
    <div>
      <input
        type="hidden"
        name="hybridSearch"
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
        label={t("hybrid-search.title")}
        description={t("hybrid-search.description")}
      />
    </div>
  );
}
