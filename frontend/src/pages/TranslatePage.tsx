import React, { useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  Check,
  ClipboardPaste,
  Copy,
  Download,
  Share2,
  Square,
  Volume2,
  X,
} from "lucide-react";
import { LanguageBar } from "../components/LanguageBar";
import { CapabilityStrip } from "../components/CapabilityStrip";
import { DetectedLanguageBadge } from "../components/DetectedLanguageBadge";
import { useWorkspace } from "../contexts/WorkspaceContext";
import { useToast } from "../contexts/ToastContext";
import { api, extractApiError } from "../lib/api";
import { TranslateResponse } from "../types";

export function TranslatePage() {
  const {
    sourceCode,
    targetCode,
    sourceLang,
    targetLang,
    getLanguage,
    setActiveDetectedCode,
  } = useWorkspace();
  const { showToast } = useToast();

  const [inputText, setInputText] = useState("");
  const [result, setResult] = useState<TranslateResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [errorInfo, setErrorInfo] = useState<{ code: string; message: string; requestId?: string } | null>(null);
  const [copied, setCopied] = useState(false);
  const [speaking, setSpeaking] = useState(false);
  const [detecting, setDetecting] = useState(false);
  const [detectedMeta, setDetectedMeta] = useState<{
    code: string;
    name?: string | null;
    confidence?: number | null;
  } | null>(null);
  const [detectError, setDetectError] = useState<string | null>(null);
  const audioRef = useRef<HTMLAudioElement | null>(null);

  const stopPlayback = () => {
    if (audioRef.current) {
      audioRef.current.pause();
      audioRef.current = null;
    }
    if (typeof window !== "undefined" && "speechSynthesis" in window) {
      window.speechSynthesis.cancel();
    }
    setSpeaking(false);
  };

  useEffect(() => {
    return () => {
      stopPlayback();
    };
  }, []);

  useEffect(() => {
    stopPlayback();
  }, [targetCode]);

  const findMatchingBrowserVoice = (langCode: string): SpeechSynthesisVoice | null => {
    if (typeof window === "undefined" || !("speechSynthesis" in window)) return null;
    const voices = window.speechSynthesis.getVoices() || [];
    if (!voices.length) return null;
    const norm = langCode.trim().toLowerCase().replace("_", "-");
    // Script-distinct variants that must never fall back to a base language voice
    if (norm === "ms-arab" || norm === "pa-arab" || norm === "nn") {
      return voices.find((v) => v.lang.toLowerCase().replace("_", "-") === norm) || null;
    }
    const preferred: Record<string, string[]> = {
      "zh-hans": ["zh-cn", "zh-sg"],
      "zh-hant": ["zh-tw"],
      yue: ["zh-hk", "yue"],
      tl: ["fil-ph", "tl-ph", "fil", "tl"],
      no: ["nb-no", "no-no", "nb", "no"],
      nb: ["nb-no", "no-no", "nb"],
    };
    const exact = voices.find((v) => v.lang.toLowerCase().replace("_", "-") === norm);
    if (exact) return exact;
    const prefList = preferred[norm];
    if (prefList) {
      for (const candidate of prefList) {
        const match = voices.find((v) => v.lang.toLowerCase().replace("_", "-") === candidate);
        if (match) return match;
      }
      return null;
    }
    const base = norm.split("-")[0];
    return (
      voices.find((v) => {
        const vl = v.lang.toLowerCase().replace("_", "-");
        return vl === base || vl.startsWith(`${base}-`);
      }) || null
    );
  };

  const maxChars = Number(localStorage.getItem("AbayaAi_max_chars") || "5000");
  const overLimit = inputText.length > maxChars;

  // Automatic debounced language detection whenever text is entered or pasted
  useEffect(() => {
    const sample = inputText.trim();
    if (sample.length < 3) {
      setDetectedMeta(null);
      setDetectError(null);
      setDetecting(false);
      return;
    }
    let cancelled = false;
    const timer = setTimeout(async () => {
      setDetecting(true);
      setDetectError(null);
      try {
        const res = await api.post("/detect", { text: sample.slice(0, 500) });
        if (cancelled) return;
        const code = res.data.language_code;
        setDetectedMeta({
          code,
          name: res.data.language_name,
          confidence: res.data.confidence,
        });
        if (code && code !== "und") {
          setActiveDetectedCode(code);
        }
      } catch (err) {
        if (!cancelled) {
          setDetectError(extractApiError(err).message);
        }
      } finally {
        if (!cancelled) setDetecting(false);
      }
    }, 550);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [inputText]);

  const detectedLangObj = result?.detected_source_language
    ? getLanguage(result.detected_source_language)
    : undefined;

  const handleTranslate = async () => {
    if (!inputText.trim()) {
      setErrorInfo({ code: "EMPTY_INPUT", message: "Enter or paste text before translating." });
      return;
    }
    if (overLimit) {
      setErrorInfo({
        code: "INPUT_TOO_LONG",
        message: `Input exceeds your configured limit of ${maxChars.toLocaleString()} characters.`,
      });
      return;
    }
    setLoading(true);
    setErrorInfo(null);
    try {
      const res = await api.post<TranslateResponse>("/translate/text", {
        text: inputText,
        source_language: sourceCode,
        target_language: targetCode,
        feature: "text",
      });
      setResult(res.data);
      if (res.data.detected_source_language) {
        setActiveDetectedCode(res.data.detected_source_language);
        setDetectedMeta({
          code: res.data.detected_source_language,
          confidence: res.data.detected_confidence,
        });
      }
    } catch (err) {
      setErrorInfo(extractApiError(err));
    } finally {
      setLoading(false);
    }
  };

  const handleCopy = async () => {
    if (!result?.translation) return;
    await navigator.clipboard.writeText(result.translation);
    setCopied(true);
    showToast("Translation copied to clipboard.");
    setTimeout(() => setCopied(false), 2000);
  };

  const handlePaste = async () => {
    if (typeof navigator === "undefined" || !navigator.clipboard?.readText) {
      showToast("Clipboard paste is not supported in this browser. Use Ctrl+V / Cmd+V.", "error");
      return;
    }
    try {
      const text = await navigator.clipboard.readText();
      if (!text) {
        showToast("Clipboard is empty.", "error");
        return;
      }
      setInputText(text);
      setErrorInfo(null);
      showToast("Text pasted from clipboard.");
    } catch {
      showToast("Clipboard access denied. Allow paste permission or use Ctrl+V / Cmd+V.", "error");
    }
  };

  const handleDownload = () => {
    if (!result?.translation) return;
    const blob = new Blob([result.translation], { type: "text/plain;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `translation_${result.target_language}.txt`;
    a.click();
    URL.revokeObjectURL(url);
    showToast("Downloaded TXT file.");
  };

  const handleShare = async () => {
    if (!result?.translation) return;
    if (navigator.share) {
      try {
        await navigator.share({ title: "AbayaAI Translation", text: result.translation });
        return;
      } catch {
        // user cancelled
      }
    }
    await handleCopy();
  };

  const handleListen = async () => {
    if (!result?.translation) return;
    if (speaking) {
      stopPlayback();
      return;
    }
    setSpeaking(true);
    const speakLang = result.target_language || targetCode;
    const speakLabel = getLanguage(speakLang)?.display_name || targetLang?.display_name || speakLang;
    try {
      // Primary: real server-side neural TTS (verified native voice MP3, never English fallback)
      const res = await api.post("/speech/synthesize-url", {
        text: result.translation,
        language: speakLang,
      });
      const audio = new Audio(res.data.audio_url);
      audioRef.current = audio;
      audio.onended = () => setSpeaking(false);
      audio.onerror = () => {
        setSpeaking(false);
        showToast("Generated audio failed to play. Please retry.", "error");
      };
      await audio.play();
      showToast(`Playing neural voice (${res.data.voice}).`);
    } catch (err) {
      const apiErr = extractApiError(err);
      // Only fall back to browser speech synthesis if a genuinely matching native voice exists.
      // Never silently read non-English text using the browser's default English voice.
      const matchedVoice = findMatchingBrowserVoice(speakLang);
      if (matchedVoice && typeof window !== "undefined" && "speechSynthesis" in window) {
        window.speechSynthesis.cancel();
        const utter = new SpeechSynthesisUtterance(result.translation);
        utter.voice = matchedVoice;
        utter.lang = matchedVoice.lang;
        utter.onend = () => setSpeaking(false);
        utter.onerror = () => {
          setSpeaking(false);
          showToast(`Speech playback failed for ${speakLabel}.`, "error");
        };
        window.speechSynthesis.speak(utter);
        showToast(`Playing via matching browser voice (${matchedVoice.name}).`);
      } else {
        setSpeaking(false);
        const msg =
          apiErr.code === "TTS_LANGUAGE_UNSUPPORTED"
            ? `Natural speech is not currently available for ${speakLabel}. No unrelated fallback voice was used.`
            : apiErr.message || `Text-to-speech is unavailable for ${speakLabel}.`;
        showToast(msg, "error");
      }
    }
  };

  return (
    <div className="flex flex-col flex-1">
      <LanguageBar />

      <div className="mb-8 flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="kicker mb-2.5">Text Mode · Shared Translation Engine</p>
          <h1 className="font-serif text-2xl sm:text-[28px] font-bold tracking-tight leading-none">
            Text translation
          </h1>
        </div>
        {result && (
          <div className="text-xs lux-muted">
            Detected:{" "}
            <span className="lux-accent font-medium">
              {detectedLangObj?.display_name || result.detected_source_language || sourceCode}
            </span>
            {typeof result.detected_confidence === "number" && (
              <span className="lux-subtle ml-1.5 tabular-nums">
                ({Math.round(result.detected_confidence * 100)}%)
              </span>
            )}
            <span className="mx-2 lux-subtle">→</span>
            <span className="lux-text">{targetLang?.display_name || result.target_language}</span>
          </div>
        )}
      </div>

      {errorInfo && (
        <div
          role="alert"
          className="mb-5 px-5 py-3.5 lux-panel border-amber-500/50 flex items-start justify-between gap-4 text-xs"
        >
          <div className="flex items-start gap-3">
            <AlertTriangle className="w-4 h-4 text-amber-400 shrink-0 mt-0.5" />
            <div>
              <div className="text-amber-300 font-medium mb-0.5">
                {errorInfo.code}
                {errorInfo.requestId && (
                  <span className="ml-2 lux-subtle font-mono">({errorInfo.requestId})</span>
                )}
              </div>
              <div className="lux-text leading-relaxed">{errorInfo.message}</div>
            </div>
          </div>
          <button type="button" onClick={() => setErrorInfo(null)} aria-label="Dismiss error" className="lux-muted">
            <X className="w-4 h-4" />
          </button>
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-5 flex-1 min-h-[390px]">
        {/* Source Panel */}
        <section className="lux-panel p-6 sm:p-8 min-h-[360px] flex flex-col">
          <div className="text-[10px] uppercase tracking-[0.2em] lux-subtle mb-3">
            Original Input · {sourceCode === "auto" ? "Auto-detect" : sourceLang?.display_name || sourceCode}
          </div>
          <textarea
            value={inputText}
            onChange={(e) => setInputText(e.target.value)}
            onKeyDown={(e) => {
              if ((e.metaKey || e.ctrlKey) && e.key === "Enter") {
                e.preventDefault();
                void handleTranslate();
              }
            }}
            dir={sourceLang?.direction || "auto"}
            placeholder="Type or paste text to translate… "
            aria-label="Source text to translate"
            className="w-full flex-1 bg-transparent resize-none border-0 outline-none font-serif text-2xl sm:text-[28px] leading-snug lux-text placeholder:text-[var(--text-placeholder)]"
          />

          <div className="pt-5 mt-4 border-t lux-border flex flex-wrap items-center justify-between gap-3">
            <span className={`text-xs tabular-nums ${overLimit ? "text-rose-400 font-medium" : "lux-subtle"}`}>
              {inputText.length.toLocaleString()} / {maxChars.toLocaleString()} characters
            </span>

            <div className="flex flex-wrap items-center gap-2.5">
              <button
                type="button"
                onClick={handlePaste}
                disabled={loading}
                className="lux-btn-ghost h-10 px-4 rounded-[2px] text-xs uppercase tracking-[0.14em] inline-flex items-center gap-1.5"
                title="Paste text from clipboard"
              >
                <ClipboardPaste className="w-3.5 h-3.5" />
                Paste
              </button>
              <button
                type="button"
                onClick={() => {
                  setInputText("");
                  setResult(null);
                  setErrorInfo(null);
                  setDetectedMeta(null);
                  setDetectError(null);
                  setActiveDetectedCode(null);
                }}
                disabled={!inputText && !result}
                className="lux-btn-ghost h-10 px-5 rounded-[2px] text-xs uppercase tracking-[0.14em]"
              >
                Clear
              </button>
              <button
                type="button"
                onClick={handleTranslate}
                disabled={loading || !inputText.trim() || overLimit}
                className="lux-btn-gold h-10 px-7 rounded-[2px] text-xs font-semibold uppercase tracking-[0.16em]"
              >
                {loading ? "Translating…" : "Translate"}
              </button>
            </div>
          </div>

          <DetectedLanguageBadge
            detecting={detecting}
            detectedCode={detectedMeta?.code || null}
            detectedName={detectedMeta?.name}
            confidence={detectedMeta?.confidence}
            error={detectError}
            emptyHint="Start typing or paste text to auto-detect the source language."
          />
        </section>

        {/* Target Output Panel */}
        <section className="lux-panel p-6 sm:p-8 min-h-[360px] flex flex-col relative overflow-hidden">
          {loading && <div className="absolute inset-0 lux-shimmer pointer-events-none" />}

          <div className="text-[10px] uppercase tracking-[0.2em] lux-accent mb-3">
            Translated Output · {targetLang?.display_name || targetCode}
          </div>

          <div
            className="flex-1 font-serif text-2xl sm:text-[28px] leading-snug whitespace-pre-wrap break-words"
            dir={targetLang?.direction || "auto"}
          >
            {result?.translation ? (
              <span className="lux-text">{result.translation}</span>
            ) : (
              <span className="italic lux-subtle text-xl sm:text-2xl">
                Translation will appear here…
              </span>
            )}
          </div>

          {result?.quality_notice && (
            <div className="mt-3 text-[11px] lux-subtle">{result.quality_notice}</div>
          )}

          <div className="pt-5 mt-4 border-t lux-border flex flex-wrap items-center justify-between gap-3">
            <div className="text-xs lux-subtle">
              {result ? (
                <span>
                  Engine: <span className="lux-accent">{result.provider}</span>
                  {result.latency_ms > 0 ? ` · ${result.latency_ms}ms` : ""}
                </span>
              ) : (
                <span>Machine translation · Review important content</span>
              )}
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                onClick={handleListen}
                disabled={!result?.translation}
                className="lux-btn-ghost h-9 px-3 rounded-[2px] text-xs inline-flex items-center gap-1.5"
              >
                {speaking ? <Square className="w-3.5 h-3.5 lux-accent" /> : <Volume2 className="w-3.5 h-3.5" />}
                {speaking ? "Stop" : "Listen"}
              </button>
              <button
                type="button"
                onClick={handleDownload}
                disabled={!result?.translation}
                className="lux-btn-ghost h-9 px-3 rounded-[2px] text-xs inline-flex items-center gap-1.5"
              >
                <Download className="w-3.5 h-3.5" />
                TXT
              </button>
              <button
                type="button"
                onClick={handleShare}
                disabled={!result?.translation}
                className="lux-btn-ghost h-9 px-3 rounded-[2px] text-xs inline-flex items-center gap-1.5"
                title="Share result"
              >
                <Share2 className="w-3.5 h-3.5" />
              </button>
              <button
                type="button"
                onClick={handleCopy}
                disabled={!result?.translation}
                className="lux-btn-ghost h-9 px-4 rounded-[2px] text-xs inline-flex items-center gap-1.5"
              >
                {copied ? <Check className="w-3.5 h-3.5 lux-accent" /> : <Copy className="w-3.5 h-3.5" />}
                {copied ? "Copied" : "Copy"}
              </button>
            </div>
          </div>
        </section>
      </div>

      <CapabilityStrip activeFeature="text" />
    </div>
  );
}
