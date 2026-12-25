import React, { useEffect, useRef, useState } from "react";
import { AlertTriangle, Copy, Download, Mic, Pause, Play, Square, Upload, Volume2 } from "lucide-react";
import { LanguageBar } from "../components/LanguageBar";
import { CapabilityStrip } from "../components/CapabilityStrip";
import { DetectedLanguageBadge } from "../components/DetectedLanguageBadge";
import { useWorkspace } from "../contexts/WorkspaceContext";
import { useToast } from "../contexts/ToastContext";
import { api, extractApiError } from "../lib/api";

interface AudioResult {
  original_audio_url?: string | null;
  detected_source_language?: string | null;
  transcript: string;
  target_language: string;
  translated_text: string;
  provider?: string | null;
  stt_engine?: string;
  translated_audio_url?: string | null;
  translated_audio_download_url?: string | null;
  tts_voice?: string | null;
  warnings?: string[];
}

export function VoicePage() {
  const { sourceCode, targetCode, targetLang, getLanguage, setActiveDetectedCode } = useWorkspace();
  const { showToast } = useToast();

  const fileInputRef = useRef<HTMLInputElement>(null);
  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  const recognitionRef = useRef<any>(null);
  const ttsAudioRef = useRef<HTMLAudioElement | null>(null);

  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [localAudioUrl, setLocalAudioUrl] = useState<string | null>(null);
  const [recording, setRecording] = useState(false);
  const [liveTranscript, setLiveTranscript] = useState("");
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState<AudioResult | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [isPlayingTts, setIsPlayingTts] = useState(false);
  const [ttsDuration, setTtsDuration] = useState<number | null>(null);
  const [detecting, setDetecting] = useState(false);
  const [detectedMeta, setDetectedMeta] = useState<{
    code: string;
    name?: string | null;
    confidence?: number | null;
  } | null>(null);
  const [detectError, setDetectError] = useState<string | null>(null);

  const speechApiSupported =
    typeof window !== "undefined" &&
    ("SpeechRecognition" in window || "webkitSpeechRecognition" in window);

  useEffect(() => {
    return () => {
      ttsAudioRef.current?.pause();
      try {
        recognitionRef.current?.stop();
      } catch {
        // Ignore cleanup stop errors
      }
    };
  }, []);

  // Auto-detect from live microphone transcript as user speaks
  useEffect(() => {
    const sample = liveTranscript.trim();
    if (sample.length < 3 || recording) return;
    let cancelled = false;
    (async () => {
      setDetecting(true);
      setDetectError(null);
      try {
        const res = await api.post("/detect", { text: sample.slice(0, 500) });
        if (cancelled) return;
        setDetectedMeta({
          code: res.data.language_code,
          name: res.data.language_name,
          confidence: res.data.confidence,
        });
        if (res.data.language_code && res.data.language_code !== "und") {
          setActiveDetectedCode(res.data.language_code);
        }
      } catch (err) {
        if (!cancelled) setDetectError(extractApiError(err).message);
      } finally {
        if (!cancelled) setDetecting(false);
      }
    })();
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [liveTranscript, recording]);

  const detectAudioFileLanguage = async (file: File) => {
    setDetecting(true);
    setDetectError(null);
    setDetectedMeta(null);
    try {
      const form = new FormData();
      form.append("file", file);
      const res = await api.post("/detect/audio", form, {
        headers: { "Content-Type": "multipart/form-data" },
      });
      setDetectedMeta({
        code: res.data.language_code,
        name: res.data.language_name,
        confidence: res.data.confidence,
      });
      if (res.data.language_code && res.data.language_code !== "und") {
        setActiveDetectedCode(res.data.language_code);
      }
    } catch (err) {
      setDetectError(extractApiError(err).message);
    } finally {
      setDetecting(false);
    }
  };

  const onFilePick = (file: File) => {
    const ext = file.name.slice(file.name.lastIndexOf(".")).toLowerCase();
    if (![".mp3", ".wav", ".m4a", ".webm", ".ogg", ".flac"].includes(ext)) {
      setErrorMsg(`Unsupported audio format (${ext}). Supported: MP3, WAV, M4A, WEBM, OGG, FLAC.`);
      return;
    }
    setErrorMsg(null);
    setLiveTranscript("");
    setSelectedFile(file);
    if (localAudioUrl) URL.revokeObjectURL(localAudioUrl);
    setLocalAudioUrl(URL.createObjectURL(file));
    void detectAudioFileLanguage(file);
  };

  const startRecording = async () => {
    setErrorMsg(null);
    setLiveTranscript("");
    setResult(null);
    chunksRef.current = [];

    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const mr = new MediaRecorder(stream);
      mr.ondataavailable = (e) => {
        if (e.data.size > 0) chunksRef.current.push(e.data);
      };
      mr.onstop = () => {
        stream.getTracks().forEach((t) => t.stop());
        const blob = new Blob(chunksRef.current, { type: "audio/webm" });
        const recordedFile = new File([blob], "recording.webm", { type: "audio/webm" });
        setSelectedFile(recordedFile);
        if (localAudioUrl) URL.revokeObjectURL(localAudioUrl);
        setLocalAudioUrl(URL.createObjectURL(blob));
      };
      mediaRecorderRef.current = mr;
      mr.start();
      setRecording(true);

      // Run browser live speech recognition simultaneously for instant zero-key transcription
      if (speechApiSupported) {
        const SR = (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition;
        const rec = new SR();
        rec.lang = sourceCode === "auto" ? "en-US" : sourceCode;
        rec.continuous = true;
        rec.interimResults = true;
        rec.onresult = (evt: any) => {
          let full = "";
          for (let i = 0; i < evt.results.length; i++) {
            full += evt.results[i][0].transcript;
          }
          setLiveTranscript(full.trim());
        };
        rec.onerror = () => {
          // Audio recording still works cleanly
        };
        recognitionRef.current = rec;
        try {
          rec.start();
        } catch {
          // Ignore duplicate start
        }
      }
    } catch {
      setErrorMsg("Microphone access denied or unavailable. Please grant permission or upload an audio file.");
    }
  };

  const stopRecording = () => {
    if (mediaRecorderRef.current && recording) {
      mediaRecorderRef.current.stop();
    }
    try {
      recognitionRef.current?.stop();
    } catch {
      // Ignore
    }
    setRecording(false);
  };

  const handleTranslateAudio = async () => {
    setErrorMsg(null);
    setLoading(true);
    setTtsDuration(null);

    try {
      // Path A: Live transcript captured from microphone -> shared translation engine + neural TTS MP3
      if (liveTranscript.trim()) {
        const tr = await api.post("/translate/text", {
          text: liveTranscript.trim(),
          source_language: sourceCode,
          target_language: targetCode,
          feature: "text",
        });

        let audioUrl: string | null = null;
        let downloadUrl: string | null = null;
        let ttsVoice: string | null = null;
        const warnings: string[] = [];
        try {
          const tts = await api.post("/speech/synthesize-url", {
            text: tr.data.translation,
            language: targetCode,
          });
          audioUrl = tts.data.audio_url;
          downloadUrl = tts.data.download_url;
          ttsVoice = tts.data.voice;
        } catch (ttsErr) {
          warnings.push(`Neural TTS unavailable: ${extractApiError(ttsErr).message}`);
        }

        setResult({
          original_audio_url: localAudioUrl,
          detected_source_language: tr.data.detected_source_language || sourceCode,
          transcript: liveTranscript.trim(),
          target_language: targetCode,
          translated_text: tr.data.translation,
          provider: tr.data.provider,
          stt_engine: "browser_web_speech",
          translated_audio_url: audioUrl,
          translated_audio_download_url: downloadUrl,
          tts_voice: ttsVoice,
          warnings,
        });
        if (audioUrl) {
          showToast("Audio transcribed, translated & synthesized.");
        } else {
          showToast("Audio transcribed and translated. Speech synthesis is unavailable for this language.", "error");
        }
        return;
      }

      // Path B: Uploaded audio file -> backend STT -> shared translation engine -> neural TTS MP3
      if (!selectedFile) {
        setErrorMsg("Upload an audio file or record from your microphone first.");
        return;
      }
      const form = new FormData();
      form.append("file", selectedFile);
      form.append("source_language", sourceCode);
      form.append("target_language", targetCode);
      const res = await api.post<AudioResult>("/translate/audio", form, {
        headers: { "Content-Type": "multipart/form-data" },
      });
      setResult({
        ...res.data,
        translated_audio_download_url: res.data.translated_audio_url
          ? `${res.data.translated_audio_url}?download=true`
          : null,
      });
      if (res.data.translated_audio_url) {
        showToast("Audio translated successfully.");
      } else {
        showToast("Audio translated. Speech synthesis is unavailable for this language.", "error");
      }
    } catch (err) {
      setErrorMsg(extractApiError(err).message);
    } finally {
      setLoading(false);
    }
  };

  const togglePlayTts = () => {
    const el = ttsAudioRef.current;
    if (!el) return;
    if (isPlayingTts) {
      el.pause();
      setIsPlayingTts(false);
    } else {
      void el.play();
      setIsPlayingTts(true);
    }
  };

  const copyTranslated = async () => {
    if (!result?.translated_text) return;
    await navigator.clipboard.writeText(result.translated_text);
    showToast("Translated text copied.");
  };

  const downloadTxt = () => {
    if (!result?.translated_text) return;
    const blob = new Blob([result.translated_text], { type: "text/plain;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `audio_translation_${targetCode}.txt`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const detectedLangLabel = result?.detected_source_language
    ? getLanguage(result.detected_source_language)?.display_name || result.detected_source_language
    : sourceCode;

  return (
    <div className="flex flex-col flex-1">
      <LanguageBar />

      <div className="mb-8">
        <p className="kicker mb-2.5">Voice Mode · STT → Shared Engine → Neural TTS</p>
        <h1 className="font-serif text-2xl sm:text-[28px] font-bold tracking-tight leading-none">
          Audio translation
        </h1>
      </div>

      {errorMsg && (
        <div role="alert" className="mb-5 px-5 py-3.5 lux-panel border-amber-500/50 flex items-start gap-3 text-xs">
          <AlertTriangle className="w-4 h-4 text-amber-400 shrink-0 mt-0.5" />
          <span className="lux-text leading-relaxed">{errorMsg}</span>
        </div>
      )}

      {/* Input Section: Record OR Upload */}
      <section className="lux-panel p-6 sm:p-8 mb-6">
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-8 items-center">
        <div className="flex flex-col items-center text-center gap-4">
          <button
            type="button"
            onClick={recording ? stopRecording : startRecording}
            aria-label={recording ? "Stop recording" : "Start recording"}
            className={`w-20 h-20 rounded-full border-2 flex items-center justify-center lux-accent transition-all ${
              recording ? "mic-pulse bg-[var(--accent-soft)]" : "hover:bg-[var(--accent-soft)]"
            }`}
            style={{ borderColor: "var(--accent)" }}
          >
            {recording ? <Square className="w-6 h-6" /> : <Mic className="w-7 h-7" strokeWidth={1.5} />}
          </button>
          <div className="text-xs lux-muted max-w-sm">
            {recording
              ? "Recording… speak clearly, then click stop to review."
              : "Click to record live from your microphone (MP3/WEBM playback before submit)."}
          </div>
          {liveTranscript && (
            <div className="w-full p-3 border lux-border bg-[var(--bg-canvas)] text-xs lux-text text-left">
              <span className="text-[10px] uppercase tracking-[0.16em] lux-accent block mb-1">
                Live Transcript{sourceCode === "auto" ? " (browser STT defaulted to en-US)" : ""}
              </span>
              {liveTranscript}
            </div>
          )}
        </div>

        <div className="lg:border-l lux-border lg:pl-8 flex flex-col gap-4">
          <button
            type="button"
            onClick={() => fileInputRef.current?.click()}
            className="p-6 border border-dashed lux-border text-center hover:border-[var(--accent)] transition-colors flex flex-col items-center gap-2"
          >
            <Upload className="w-5 h-5 lux-accent" />
            <span className="text-sm lux-text">
              {selectedFile ? selectedFile.name : "Upload audio file (MP3, WAV, M4A, WEBM)"}
            </span>
            <span className="text-[11px] lux-subtle">
              WAV/FLAC transcribes directly on backend · Cloud Whisper supported via OPENAI_AUDIO_API_KEY
            </span>
          </button>
          <input
            ref={fileInputRef}
            type="file"
            accept=".mp3,.wav,.m4a,.webm,.ogg,.flac,audio/*"
            className="hidden"
            onChange={(e) => {
              const f = e.target.files?.[0];
              if (f) onFilePick(f);
            }}
          />

          {localAudioUrl && (
            <div>
              <div className="text-[10px] uppercase tracking-[0.16em] lux-subtle mb-1.5">
                Preview Recorded / Uploaded Audio
              </div>
              <audio controls src={localAudioUrl} className="w-full h-9" />
            </div>
          )}

          <button
            type="button"
            onClick={handleTranslateAudio}
            disabled={loading || recording || (!selectedFile && !liveTranscript.trim())}
            className="lux-btn-gold h-11 px-7 rounded-[2px] text-xs font-semibold uppercase tracking-[0.16em]"
          >
            {loading ? "Transcribing & Translating…" : "Translate Audio"}
          </button>
        </div>
        </div>

        <div className="pt-4 mt-4 border-t lux-border">
          <DetectedLanguageBadge
            detecting={detecting}
            detectedCode={detectedMeta?.code || result?.detected_source_language || null}
            detectedName={detectedMeta?.name}
            confidence={detectedMeta?.confidence}
            error={detectError}
            emptyHint="Upload an audio file or record from your microphone to auto-detect the source language."
          />
        </div>
      </section>

      {/* Three Clearly Separated Output Sections */}
      {result && (
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-5 flex-1">
          {/* A. Original Audio */}
          <section className="lux-panel p-6 flex flex-col gap-4">
            <div className="border-b lux-border pb-3">
              <div className="text-[10px] uppercase tracking-[0.2em] lux-subtle">Original Audio</div>
              <div className="text-xs lux-muted mt-1">
                Detected: <span className="lux-text">{detectedLangLabel}</span>
                {result.stt_engine && <span className="lux-subtle"> · {result.stt_engine}</span>}
              </div>
            </div>
            {result.original_audio_url && (
              <audio controls src={result.original_audio_url} className="w-full h-9" />
            )}
            <div className="flex-1 text-sm lux-muted leading-relaxed whitespace-pre-wrap">
              {result.transcript}
            </div>
          </section>

          {/* B. Translated Text */}
          <section className="lux-panel p-6 flex flex-col gap-4">
            <div className="border-b lux-border pb-3 flex items-center justify-between gap-2">
              <div className="text-[10px] uppercase tracking-[0.2em] lux-accent">
                Translated Text ({targetLang?.display_name || targetCode})
              </div>
              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  onClick={downloadTxt}
                  className="lux-btn-ghost h-7 px-2.5 rounded-[2px] text-[10px] uppercase inline-flex items-center gap-1"
                >
                  <Download className="w-3 h-3" /> TXT
                </button>
                <button
                  type="button"
                  onClick={copyTranslated}
                  className="lux-btn-ghost h-7 px-2.5 rounded-[2px] text-[10px] uppercase inline-flex items-center gap-1"
                >
                  <Copy className="w-3 h-3" /> Copy
                </button>
              </div>
            </div>
            <div
              dir={targetLang?.direction || "auto"}
              className="flex-1 font-serif text-2xl leading-snug lux-text whitespace-pre-wrap"
            >
              {result.translated_text}
            </div>
          </section>

          {/* C. Translated Audio */}
          <section className="lux-panel p-6 flex flex-col gap-4">
            <div className="border-b lux-border pb-3 flex items-center justify-between gap-2">
              <div className="text-[10px] uppercase tracking-[0.2em] lux-accent">Translated Audio</div>
              {result.translated_audio_download_url && (
                <a
                  href={result.translated_audio_download_url}
                  className="lux-btn-gold h-7 px-3 rounded-[2px] text-[10px] font-semibold uppercase inline-flex items-center gap-1"
                >
                  <Download className="w-3 h-3" /> MP3
                </a>
              )}
            </div>

            {result.translated_audio_url ? (
              <div className="flex-1 flex flex-col justify-center gap-4">
                <audio
                  ref={ttsAudioRef}
                  src={result.translated_audio_url}
                  onLoadedMetadata={(e) => setTtsDuration(e.currentTarget.duration)}
                  onEnded={() => setIsPlayingTts(false)}
                  className="w-full"
                  controls
                />
                <div className="flex items-center justify-between text-xs lux-muted">
                  <button
                    type="button"
                    onClick={togglePlayTts}
                    className="lux-btn-ghost h-9 px-4 rounded-[2px] text-xs inline-flex items-center gap-1.5"
                  >
                    {isPlayingTts ? <Pause className="w-3.5 h-3.5" /> : <Play className="w-3.5 h-3.5" />}
                    {isPlayingTts ? "Pause" : "Play speech"}
                  </button>
                  <span className="tabular-nums">
                    {ttsDuration ? `${ttsDuration.toFixed(1)}s` : "Neural MP3"}
                  </span>
                </div>
                {result.tts_voice && (
                  <div className="text-[11px] lux-subtle flex items-center gap-1.5">
                    <Volume2 className="w-3.5 h-3.5 lux-accent" />
                    Voice: {result.tts_voice}
                  </div>
                )}
                {result.warnings && result.warnings.length > 0 && (
                  <div className="space-y-1.5 pt-2 border-t lux-border">
                    {result.warnings.map((w, idx) => (
                      <div key={idx} className="text-[11px] text-amber-300/90 flex items-start gap-1.5">
                        <AlertTriangle className="w-3.5 h-3.5 text-amber-400 shrink-0 mt-0.5" />
                        <span>{w}</span>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            ) : (
              <div className="space-y-2.5 text-xs">
                <div className="p-3.5 border border-amber-500/40 bg-amber-500/5 text-amber-200/95 flex items-start gap-2.5 leading-relaxed">
                  <AlertTriangle className="w-4 h-4 text-amber-400 shrink-0 mt-0.5" />
                  <div className="space-y-1">
                    <div className="font-medium text-amber-300">
                      Speech audio unavailable for {targetLang?.display_name || targetCode}
                    </div>
                    {(result.warnings && result.warnings.length > 0
                      ? result.warnings
                      : ["No suitable native voice is available from the configured speech engine."]
                    ).map((w, idx) => (
                      <div key={idx} className="text-[11px] lux-text/90">
                        {w}
                      </div>
                    ))}
                  </div>
                </div>
              </div>
            )}
          </section>
        </div>
      )}

      <CapabilityStrip activeFeature="stt" />
    </div>
  );
}
