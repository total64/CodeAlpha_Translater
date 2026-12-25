import React, { useMemo, useState } from "react";
import { Search } from "lucide-react";
import { useTheme } from "../contexts/ThemeContext";
import { useWorkspace } from "../contexts/WorkspaceContext";
import { useToast } from "../contexts/ToastContext";

export function SettingsPage() {
  const { theme, toggleTheme } = useTheme();
  const { languages, health } = useWorkspace();
  const { showToast } = useToast();

  const [maxChars, setMaxChars] = useState(() => localStorage.getItem("AbayaAi_max_chars") || "5000");
  const [matrixQuery, setMatrixQuery] = useState("");
  const [dirFilter, setDirFilter] = useState<"all" | "ltr" | "rtl">("all");

  const filteredLangs = useMemo(() => {
    const q = matrixQuery.trim().toLowerCase();
    return languages.filter((l) => {
      if (dirFilter !== "all" && l.direction !== dirFilter) return false;
      if (!q) return true;
      return (
        l.display_name.toLowerCase().includes(q) ||
        l.native_name.toLowerCase().includes(q) ||
        l.code.toLowerCase().includes(q) ||
        l.script.toLowerCase().includes(q)
      );
    });
  }, [languages, matrixQuery, dirFilter]);

  const handleMaxChars = (val: string) => {
    setMaxChars(val);
    localStorage.setItem("AbayaAi_max_chars", val);
    showToast(`Max input length set to ${Number(val).toLocaleString()} characters.`);
  };

  return (
    <div className="flex flex-col flex-1 gap-8">
      <div>
        <p className="kicker mb-2.5">Preferences &amp; Registry</p>
        <h1 className="font-serif text-2xl sm:text-[28px] font-bold tracking-tight leading-none">
          Settings &amp; Capability Matrix
        </h1>
      </div>

      {/* 2-col preference cards (no accounts) */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <section className="lux-panel p-6 space-y-5">
          <h2 className="text-xs uppercase tracking-[0.18em] lux-accent border-b lux-border pb-3">
            Appearance &amp; Workspace
          </h2>

          <div className="flex items-center justify-between gap-4">
            <div>
              <div className="text-sm lux-text">Theme Mode</div>
              <div className="text-xs lux-subtle">
                Currently {theme === "dark" ? "Obsidian & Gold (Dark)" : "Alabaster & Bronze (Light)"}
              </div>
            </div>
            <button
              type="button"
              onClick={toggleTheme}
              className="lux-btn-ghost h-9 px-4 rounded-[2px] text-xs uppercase tracking-[0.14em]"
            >
              Switch to {theme === "dark" ? "Light" : "Dark"}
            </button>
          </div>

          <div className="flex items-center justify-between gap-4">
            <div>
              <div className="text-sm lux-text">Max Input Characters</div>
              <div className="text-xs lux-subtle">Client-side guard rail (backend max 10,000)</div>
            </div>
            <select
              value={maxChars}
              onChange={(e) => handleMaxChars(e.target.value)}
              className="h-9 px-3 text-xs lux-input rounded-[2px]"
            >
              <option value="2000">2,000</option>
              <option value="5000">5,000</option>
              <option value="10000">10,000</option>
            </select>
          </div>
        </section>

        <section className="lux-panel p-6 space-y-4">
          <h2 className="text-xs uppercase tracking-[0.18em] lux-accent border-b lux-border pb-3">
            Active Shared Translation Engine
          </h2>
          <div className="text-xs lux-muted space-y-2 leading-relaxed">
            <div>
              Status:{" "}
              <span className={health?.live_translation_ready ? "lux-accent font-medium" : "text-amber-400"}>
                {health?.live_translation_ready ? "Live & Operational" : "Awaiting Provider"}
              </span>
            </div>
            <div>
              Enabled engines:{" "}
              <span className="font-mono lux-text">
                {health?.enabled_providers?.length ? health.enabled_providers.join(", ") : "none"}
              </span>
            </div>
            <div className="lux-subtle pt-1">
              All four modes (Text, Document, Image, Audio) route through this single backend translation
              orchestrator. Commercial API keys configured in <code className="font-mono">.env</code>{" "}
              automatically take higher priority.
            </div>
          </div>
        </section>
      </div>

      {/* Live Global Language Capability Matrix */}
      <section className="lux-panel flex flex-col">
        <div className="p-5 border-b lux-border flex flex-wrap items-center justify-between gap-4">
          <div>
            <h2 className="font-serif text-2xl">Global Language Capability Matrix</h2>
            <p className="text-xs lux-subtle mt-1">
              {languages.length} standardized BCP 47 entries from the backend database
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <div className="relative">
              <Search className="w-3.5 h-3.5 lux-muted absolute left-3 top-1/2 -translate-y-1/2" />
              <input
                type="text"
                value={matrixQuery}
                onChange={(e) => setMatrixQuery(e.target.value)}
                placeholder="Filter languages…"
                className="h-9 pl-9 pr-3 text-xs lux-input rounded-[2px] w-52"
              />
            </div>
            <select
              value={dirFilter}
              onChange={(e) => setDirFilter(e.target.value as any)}
              className="h-9 px-3 text-xs lux-input rounded-[2px]"
            >
              <option value="all">All scripts</option>
              <option value="ltr">LTR only</option>
              <option value="rtl">RTL only</option>
            </select>
          </div>
        </div>

        <div className="overflow-x-auto max-h-[480px] overflow-y-auto">
          <table className="w-full text-left text-xs">
            <thead className="sticky top-0 bg-[var(--bg-rail)] border-b lux-border text-[10px] uppercase tracking-[0.18em] lux-subtle">
              <tr>
                <th className="py-3 px-5 font-medium">Language</th>
                <th className="py-3 px-5 font-medium">Code</th>
                <th className="py-3 px-5 font-medium">Script</th>
                <th className="py-3 px-5 font-medium">Capabilities</th>
              </tr>
            </thead>
            <tbody className="divide-y lux-border">
              {filteredLangs.map((lang) => (
                <tr key={lang.code} className="lux-hover">
                  <td className="py-3 px-5">
                    <span className="font-serif text-lg lux-text mr-2" dir={lang.direction}>
                      {lang.native_name}
                    </span>
                    <span className="lux-muted">{lang.display_name}</span>
                  </td>
                  <td className="py-3 px-5 font-mono lux-accent">{lang.code}</td>
                  <td className="py-3 px-5 lux-muted">
                    {lang.script} · {lang.direction.toUpperCase()}
                  </td>
                  <td className="py-3 px-5">
                    <div className="flex flex-wrap gap-1">
                      {(["text", "detect", "document", "ocr", "stt", "tts"] as const).map((cap) => (
                        <span
                          key={cap}
                          className={`lux-cap-badge ${lang.capabilities[cap] ? "" : "unavailable"}`}
                        >
                          {cap}
                        </span>
                      ))}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
