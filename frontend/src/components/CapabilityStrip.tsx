import React from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../lib/api";
import { useWorkspace } from "../contexts/WorkspaceContext";
import { DirectionAvailability } from "../types";

export function CapabilityStrip({ activeFeature = "text" }: { activeFeature?: string }) {
  const { sourceCode, targetCode, sourceLang, targetLang, health } = useWorkspace();

  const { data: avail } = useQuery<DirectionAvailability>({
    queryKey: ["direction-cap", sourceCode, targetCode, activeFeature],
    queryFn: async () =>
      (
        await api.get<DirectionAvailability>("/capabilities", {
          params: { source: sourceCode, target: targetCode, feature: activeFeature },
        })
      ).data,
    enabled: Boolean(targetCode),
    staleTime: 15_000,
  });

  const srcLabel = sourceCode === "auto" ? "Auto-detect" : sourceLang?.display_name || sourceCode;
  const tgtLabel = targetLang?.display_name || targetCode;
  const liveReady = health?.live_translation_ready;

  return (
    <div id="shared-capability-strip-wrap" className="mt-5">
      <div className="lux-panel px-5 py-3.5 text-xs flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
          <span className="lux-text font-medium">
            {srcLabel} → {tgtLabel}
          </span>
          <span className="lux-subtle">
            {activeFeature.toUpperCase()} ·{" "}
            {avail?.available
              ? `Verified via ${avail.providers.join(", ")}`
              : liveReady
              ? avail?.reason || "Pending capability verification"
              : "No live provider configured yet"}
          </span>
          <span
            className={`px-2 py-0.5 text-[10px] uppercase tracking-[0.14em] rounded-[2px] border ${
              avail?.available
                ? "lux-accent border-[var(--accent)]"
                : "text-amber-400 border-amber-500/40"
            }`}
          >
            {avail?.available ? `${activeFeature} supported` : "pending provider"}
          </span>
        </div>
        <div className="lux-subtle tabular-nums">
          {health?.catalogue_languages ?? "—"} languages in live DB catalogue
        </div>
      </div>
    </div>
  );
}
