import React, { createContext, useContext, useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../lib/api";
import { HealthStatus, Language } from "../types";

interface WorkspaceContextValue {
  languages: Language[];
  languagesLoading: boolean;
  languagesError: boolean;
  refetchLanguages: () => void;
  health: HealthStatus | undefined;
  sourceCode: string;
  targetCode: string;
  setSourceCode: (code: string) => void;
  setTargetCode: (code: string) => void;
  swapLanguages: () => boolean;
  recentCodes: string[];
  getLanguage: (code: string) => Language | undefined;
  sourceLang: Language | undefined;
  targetLang: Language | undefined;
  activeDetectedCode: string | null;
  setActiveDetectedCode: (code: string | null) => void;
}

const WorkspaceContext = createContext<WorkspaceContextValue | undefined>(undefined);
const RECENT_KEY = "AbayaAi_recent_langs";

export function WorkspaceProvider({ children }: { children: React.ReactNode }) {
  const [sourceCode, setSourceState] = useState<string>("auto");
  const [targetCode, setTargetState] = useState<string>("fr");
  const [activeDetectedCode, setActiveDetectedCode] = useState<string | null>(null);
  const [recentCodes, setRecentCodes] = useState<string[]>(() => {
    try {
      return JSON.parse(localStorage.getItem(RECENT_KEY) || "[]");
    } catch {
      return [];
    }
  });

  const pushRecent = (code: string) => {
    if (!code || code === "auto") return;
    setRecentCodes((prev) => {
      const next = [code, ...prev.filter((c) => c !== code)].slice(0, 6);
      localStorage.setItem(RECENT_KEY, JSON.stringify(next));
      return next;
    });
  };

  const setSourceCode = (code: string) => {
    setSourceState(code);
    setActiveDetectedCode(null);
    pushRecent(code);
  };

  const setTargetCode = (code: string) => {
    setTargetState(code);
    pushRecent(code);
  };

  const {
    data: languages = [],
    isLoading: languagesLoading,
    isError: languagesError,
    refetch: refetchLanguages,
  } = useQuery<Language[]>({
    queryKey: ["languages"],
    queryFn: async () => (await api.get<Language[]>("/languages")).data,
    staleTime: 60_000,
  });

  const { data: health } = useQuery<HealthStatus>({
    queryKey: ["health"],
    queryFn: async () => (await api.get<HealthStatus>("/health")).data,
    staleTime: 30_000,
  });

  const langMap = useMemo(() => {
    const map = new Map<string, Language>();
    for (const l of languages) map.set(l.code, l);
    return map;
  }, [languages]);

  const getLanguage = (code: string) => langMap.get(code);
  const sourceLang = sourceCode === "auto" ? undefined : langMap.get(sourceCode);
  const targetLang = langMap.get(targetCode);

  const swapLanguages = () => {
    const effectiveSource = sourceCode === "auto" ? activeDetectedCode : sourceCode;
    if (!effectiveSource) return false;
    const prevTarget = targetCode;
    setSourceState(prevTarget);
    setTargetState(effectiveSource);
    setActiveDetectedCode(null);
    return true;
  };

  return (
    <WorkspaceContext.Provider
      value={{
        languages,
        languagesLoading,
        languagesError,
        refetchLanguages,
        health,
        sourceCode,
        targetCode,
        setSourceCode,
        setTargetCode,
        swapLanguages,
        recentCodes,
        getLanguage,
        sourceLang,
        targetLang,
        activeDetectedCode,
        setActiveDetectedCode,
      }}
    >
      {children}
    </WorkspaceContext.Provider>
  );
}

export function useWorkspace() {
  const ctx = useContext(WorkspaceContext);
  if (!ctx) throw new Error("useWorkspace must be used inside WorkspaceProvider");
  return ctx;
}
