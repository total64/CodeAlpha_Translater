import React from "react";
import { Loader2, Sparkles } from "lucide-react";
import { useWorkspace } from "../contexts/WorkspaceContext";

interface DetectedLanguageBadgeProps {
  detecting: boolean;
  detectedCode: string | null;
  detectedName?: string | null;
  confidence?: number | null;
  error?: string | null;
  emptyHint?: string;
}

export function DetectedLanguageBadge({
  detecting,
  detectedCode,
  detectedName,
  confidence,
  error,
  emptyHint,
}: DetectedLanguageBadgeProps) {
  const { getLanguage } = useWorkspace();

  if (detecting) {
    return (
      <div
        role="status"
        aria-live="polite"
        className="mt-2.5 flex items-center gap-2 text-xs lux-muted"
      >
        <Loader2 className="w-3.5 h-3.5 animate-spin lux-accent shrink-0" />
        <span>Detecting source language…</span>
      </div>
    );
  }

  if (error) {
    return (
      <div className="mt-2.5 text-xs lux-subtle">
        Auto-detection unavailable: {error}
      </div>
    );
  }

  if (detectedCode === "und") {
    return (
      <div className="mt-2.5 text-xs lux-subtle">
        Detected language: <span className="text-amber-400">{detectedName || "Unable to identify"}</span>
      </div>
    );
  }

  if (detectedCode) {
    const lang = getLanguage(detectedCode);
    const display = lang?.display_name || detectedName || detectedCode;
    const native = lang?.native_name;
    return (
      <div
        role="status"
        aria-live="polite"
        className="mt-2.5 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs"
      >
        <Sparkles className="w-3.5 h-3.5 lux-accent shrink-0" />
        <span className="lux-subtle">Detected language:</span>
        <span className="lux-accent font-medium">
          {native && native !== display ? `${native} · ${display}` : display}
        </span>
        <span className="font-mono text-[10px] lux-subtle border lux-border px-1.5 py-0.5 rounded-[2px]">
          {detectedCode}
        </span>
        {typeof confidence === "number" && confidence > 0 && (
          <span className="lux-subtle tabular-nums">
            {Math.round(confidence * 100)}% confidence
          </span>
        )}
      </div>
    );
  }

  if (emptyHint) {
    return <div className="mt-2.5 text-xs lux-subtle">{emptyHint}</div>;
  }

  return null;
}
