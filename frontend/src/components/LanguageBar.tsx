import React, { useEffect, useMemo, useRef, useState } from "react";
import { ArrowLeftRight, ChevronDown, Search } from "lucide-react";
import { useWorkspace } from "../contexts/WorkspaceContext";
import { Language } from "../types";
import { useToast } from "../contexts/ToastContext";

interface DropdownProps {
  side: "source" | "target";
  value: string;
  onSelect: (code: string) => void;
  open: boolean;
  onClose: () => void;
}

function CapabilityBadges({ lang }: { lang: Language }) {
  const items: Array<{ key: keyof Language["capabilities"]; label: string }> = [
    { key: "text", label: "Text" },
    { key: "stt", label: "Voice" },
    { key: "document", label: "Docs" },
    { key: "ocr", label: "OCR" },
  ];
  return (
    <div className="flex items-center gap-1 shrink-0">
      {items.map((it) => {
        const supported = lang.capabilities[it.key];
        return (
          <span
            key={it.key}
            className={`lux-cap-badge ${supported ? "" : "unavailable"}`}
            title={supported ? `${it.label} verified` : `${it.label} pending provider verification`}
          >
            {it.label}
          </span>
        );
      })}
    </div>
  );
}

function LanguageDropdown({ side, value, onSelect, open, onClose }: DropdownProps) {
  const { languages, recentCodes } = useWorkspace();
  const [search, setSearch] = useState("");
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (open) {
      setSearch("");
      setTimeout(() => inputRef.current?.focus(), 20);
    }
  }, [open]);

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q) return languages;
    return languages.filter(
      (l) =>
        l.display_name.toLowerCase().includes(q) ||
        l.native_name.toLowerCase().includes(q) ||
        l.code.toLowerCase().includes(q) ||
        l.script.toLowerCase().includes(q) ||
        l.aliases.some((a) => a.toLowerCase().includes(q))
    );
  }, [languages, search]);

  const recentLangs = useMemo(
    () =>
      recentCodes
        .map((c) => languages.find((l) => l.code === c))
        .filter((l): l is Language => Boolean(l)),
    [recentCodes, languages]
  );

  if (!open) return null;

  const renderRow = (lang: Language) => {
    const active = value === lang.code;
    return (
      <button
        key={lang.code}
        type="button"
        onClick={() => {
          onSelect(lang.code);
          onClose();
        }}
        className={`w-full px-4 py-3 text-left flex items-center justify-between gap-3 transition-colors lux-hover ${
          active ? "bg-[var(--bg-selected)]" : ""
        }`}
        role="option"
        aria-selected={active}
      >
        <div className="min-w-0 flex items-baseline gap-2.5 flex-wrap">
          <span
            className="font-serif text-[19px] leading-tight lux-text"
            dir={lang.direction}
          >
            {lang.native_name}
          </span>
          <span className="text-xs lux-muted">{lang.display_name}</span>
          <span className="text-[11px] lux-subtle font-mono">{lang.code}</span>
          {lang.direction === "rtl" && (
            <span className="text-[10px] uppercase tracking-widest lux-accent border lux-border px-1.5 py-0.5 rounded-[2px]">
              RTL
            </span>
          )}
          <span className="text-[10px] lux-subtle hidden sm:inline">· {lang.script}</span>
        </div>
        <CapabilityBadges lang={lang} />
      </button>
    );
  };

  return (
    <div
      id={`lang-dropdown-${side}`}
      role="listbox"
      className="absolute left-0 right-0 top-[calc(100%+2px)] z-50 lux-elevated shadow-2xl"
      style={{ borderColor: "rgba(223, 195, 148, 0.35)" }}
    >
      <div className="p-3 border-b lux-border relative">
        <Search className="w-4 h-4 lux-muted absolute left-6 top-1/2 -translate-y-1/2 pointer-events-none" />
        <input
          ref={inputRef}
          type="text"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder="Search name, native name, alias, or BCP 47 code…"
          className="w-full h-11 pl-10 pr-4 text-sm lux-input rounded-[2px]"
          aria-label={`Search ${side} languages`}
        />
      </div>

      <div className="max-h-[380px] overflow-y-auto divide-y lux-border">
        {side === "source" && !search.trim() && (
          <button
            type="button"
            onClick={() => {
              onSelect("auto");
              onClose();
            }}
            className={`w-full px-4 py-3 text-left flex items-center justify-between lux-hover ${
              value === "auto" ? "bg-[var(--bg-selected)]" : ""
            }`}
            role="option"
            aria-selected={value === "auto"}
          >
            <div>
              <span className="font-serif text-[19px] lux-accent">Detect language</span>
              <span className="text-xs lux-muted ml-2.5">Automatic identification when provider supports it</span>
            </div>
            <span className="lux-cap-badge">Auto</span>
          </button>
        )}

        {!search.trim() && recentLangs.length > 0 && (
          <div>
            <div className="px-4 py-2 text-[10px] uppercase tracking-[0.2em] lux-subtle bg-[var(--bg-rail)]">
              Recent
            </div>
            <div className="divide-y lux-border">{recentLangs.map(renderRow)}</div>
          </div>
        )}

        <div>
          <div className="px-4 py-2 text-[10px] uppercase tracking-[0.2em] lux-subtle bg-[var(--bg-rail)] flex items-center justify-between">
            <span>All Languages</span>
            <span className="tabular-nums">{filtered.length} entries</span>
          </div>
          {filtered.length === 0 ? (
            <div className="px-4 py-8 text-center text-sm lux-muted">
              No languages matched &ldquo;{search}&rdquo;.
            </div>
          ) : (
            <div className="divide-y lux-border">{filtered.map(renderRow)}</div>
          )}
        </div>
      </div>

      <div className="px-4 py-2.5 border-t lux-border text-[11px] lux-subtle flex items-center justify-between gap-2 bg-[var(--bg-rail)]">
        <span>Struck-through features are pending live provider verification.</span>
        <span className="tabular-nums shrink-0">{languages.length} global languages</span>
      </div>
    </div>
  );
}

export function LanguageBar() {
  const {
    sourceCode,
    targetCode,
    setSourceCode,
    setTargetCode,
    swapLanguages,
    sourceLang,
    targetLang,
    activeDetectedCode,
    getLanguage,
  } = useWorkspace();
  const { showToast } = useToast();
  const [openSide, setOpenSide] = useState<"source" | "target" | null>(null);
  const wrapperRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const onOutside = (e: MouseEvent) => {
      if (wrapperRef.current && !wrapperRef.current.contains(e.target as Node)) {
        setOpenSide(null);
      }
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpenSide(null);
    };
    document.addEventListener("mousedown", onOutside);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onOutside);
      document.removeEventListener("keydown", onKey);
    };
  }, []);

  const detectedLang = activeDetectedCode ? getLanguage(activeDetectedCode) : undefined;

  const handleSwap = () => {
    const ok = swapLanguages();
    if (!ok) {
      showToast("Select a source language before swapping (or detect one first).", "error");
    }
  };

  return (
    <div id="shared-lang-bar" ref={wrapperRef} className="mb-5">
      <div className="grid grid-cols-1 md:grid-cols-[1fr_auto_1fr] items-center gap-3">
        {/* Source selector */}
        <div className="relative">
          <button
            type="button"
            onClick={() => setOpenSide(openSide === "source" ? null : "source")}
            className="w-full h-14 px-5 lux-panel flex items-center justify-between gap-3 transition-colors hover:border-[var(--accent)]"
            aria-expanded={openSide === "source"}
            aria-haspopup="listbox"
          >
            <div className="flex items-baseline gap-2 min-w-0 truncate">
              {sourceCode === "auto" ? (
                <>
                  <span className="font-serif text-lg lux-text">Detect language</span>
                  {detectedLang && (
                    <span className="text-xs lux-accent">· {detectedLang.display_name}</span>
                  )}
                </>
              ) : (
                <>
                  <span className="font-serif text-lg lux-text" dir={sourceLang?.direction}>
                    {sourceLang?.native_name || sourceCode}
                  </span>
                  <span className="text-xs lux-accent">· {sourceLang?.display_name || sourceCode}</span>
                </>
              )}
            </div>
            <ChevronDown
              className={`w-4 h-4 lux-muted shrink-0 transition-transform ${
                openSide === "source" ? "rotate-180" : ""
              }`}
            />
          </button>
          <LanguageDropdown
            side="source"
            value={sourceCode}
            onSelect={setSourceCode}
            open={openSide === "source"}
            onClose={() => setOpenSide(null)}
          />
        </div>

        {/* Circular Swap button */}
        <div className="flex justify-center">
          <button
            type="button"
            onClick={handleSwap}
            title="Swap source and target languages"
            aria-label="Swap source and target languages"
            className="w-11 h-11 rounded-full lux-panel flex items-center justify-center lux-accent transition-colors hover:border-[var(--accent)]"
          >
            <ArrowLeftRight className="w-4 h-4" />
          </button>
        </div>

        {/* Target selector */}
        <div className="relative">
          <button
            type="button"
            onClick={() => setOpenSide(openSide === "target" ? null : "target")}
            className="w-full h-14 px-5 lux-panel flex items-center justify-between gap-3 transition-colors hover:border-[var(--accent)]"
            aria-expanded={openSide === "target"}
            aria-haspopup="listbox"
          >
            <div className="flex items-baseline gap-2 min-w-0 truncate">
              <span className="font-serif text-lg lux-text" dir={targetLang?.direction}>
                {targetLang?.native_name || targetCode}
              </span>
              <span className="text-xs lux-muted">· {targetLang?.display_name || targetCode}</span>
            </div>
            <ChevronDown
              className={`w-4 h-4 lux-muted shrink-0 transition-transform ${
                openSide === "target" ? "rotate-180" : ""
              }`}
            />
          </button>
          <LanguageDropdown
            side="target"
            value={targetCode}
            onSelect={setTargetCode}
            open={openSide === "target"}
            onClose={() => setOpenSide(null)}
          />
        </div>
      </div>
    </div>
  );
}
