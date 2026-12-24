import React, { useRef, useState } from "react";
import { AlertTriangle, Download, FileText, Upload, X } from "lucide-react";
import { LanguageBar } from "../components/LanguageBar";
import { CapabilityStrip } from "../components/CapabilityStrip";
import { DetectedLanguageBadge } from "../components/DetectedLanguageBadge";
import { useWorkspace } from "../contexts/WorkspaceContext";
import { useToast } from "../contexts/ToastContext";
import { api, extractApiError } from "../lib/api";
import { ProcessingJob } from "../types";

const ALLOWED_EXT = [".pdf", ".docx", ".txt"];

export function DocumentsPage() {
  const { sourceCode, targetCode, targetLang, setActiveDetectedCode } = useWorkspace();
  const { showToast } = useToast();
  const fileInputRef = useRef<HTMLInputElement>(null);
  const abortRef = useRef<AbortController | null>(null);

  const [dragOver, setDragOver] = useState(false);
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [uploading, setUploading] = useState(false);
  const [uploadProgress, setUploadProgress] = useState(0);
  const [activeJob, setActiveJob] = useState<ProcessingJob | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [detecting, setDetecting] = useState(false);
  const [detectedMeta, setDetectedMeta] = useState<{
    code: string;
    name?: string | null;
    confidence?: number | null;
  } | null>(null);
  const [detectError, setDetectError] = useState<string | null>(null);

  const detectDocumentLanguage = async (file: File) => {
    setDetecting(true);
    setDetectError(null);
    setDetectedMeta(null);
    try {
      const form = new FormData();
      form.append("file", file);
      const res = await api.post("/detect/document", form, {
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

  const validateAndSet = (file: File) => {
    setErrorMsg(null);
    const ext = file.name.slice(file.name.lastIndexOf(".")).toLowerCase();
    if (!ALLOWED_EXT.includes(ext)) {
      setErrorMsg(`Unsupported format (${ext || "unknown"}). Allowed: PDF, DOCX, TXT.`);
      return;
    }
    if (file.size > 20 * 1024 * 1024) {
      setErrorMsg("File exceeds the 20 MB limit.");
      return;
    }
    setSelectedFile(file);
    void detectDocumentLanguage(file);
  };

  const handleCancel = () => {
    abortRef.current?.abort();
    setUploading(false);
    setUploadProgress(0);
    showToast("Document operation cancelled.");
  };

  const handleTranslateDocument = async () => {
    if (!selectedFile) return;
    setUploading(true);
    setUploadProgress(15);
    setErrorMsg(null);
    setActiveJob(null);

    const controller = new AbortController();
    abortRef.current = controller;

    const form = new FormData();
    form.append("file", selectedFile);
    form.append("source_language", sourceCode);
    form.append("target_language", targetCode);

    try {
      const res = await api.post<ProcessingJob>("/translate/document", form, {
        headers: { "Content-Type": "multipart/form-data" },
        signal: controller.signal,
        onUploadProgress: (evt) => {
          if (evt.total) {
            const pct = Math.round((evt.loaded / evt.total) * 45);
            setUploadProgress(Math.max(15, pct));
          }
        },
      });
      setUploadProgress(100);
      setActiveJob(res.data);
      if (res.data.status === "completed") {
        showToast("Document translated — PDF, DOCX, and TXT ready.");
      } else if (res.data.status === "failed") {
        setErrorMsg(res.data.error_message || "Document translation failed.");
      }
    } catch (err: any) {
      if (err?.code === "ERR_CANCELED") return;
      setErrorMsg(extractApiError(err).message);
    } finally {
      setUploading(false);
    }
  };

  const meta = activeJob?.result_metadata || {};
  const segments: Array<{ kind: string; original: string; translated: string }> = meta.segments || [];
  const warnings: string[] = meta.warnings || [];
  const downloads: Record<string, string> = meta.downloads || {};

  return (
    <div className="flex flex-col flex-1">
      <LanguageBar />

      <div className="mb-8 flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="kicker mb-2.5">Document Mode · Extraction, Translation &amp; Reconstruction</p>
          <h1 className="font-serif text-2xl sm:text-[28px] font-bold tracking-tight leading-none">
            Document translation
          </h1>
        </div>
        {activeJob?.status === "completed" && (
          <div className="flex flex-wrap items-center gap-2">
            {downloads.pdf && (
              <a
                href={downloads.pdf}
                className="lux-btn-gold h-9 px-4 rounded-[2px] text-[11px] font-semibold uppercase tracking-[0.14em] inline-flex items-center gap-1.5"
              >
                <Download className="w-3.5 h-3.5" />
                PDF
              </a>
            )}
            {downloads.docx && (
              <a
                href={downloads.docx}
                className="lux-btn-ghost h-9 px-4 rounded-[2px] text-[11px] uppercase tracking-[0.14em] inline-flex items-center gap-1.5"
              >
                <Download className="w-3.5 h-3.5" />
                DOCX
              </a>
            )}
            {downloads.txt && (
              <a
                href={downloads.txt}
                className="lux-btn-ghost h-9 px-4 rounded-[2px] text-[11px] uppercase tracking-[0.14em] inline-flex items-center gap-1.5"
              >
                <Download className="w-3.5 h-3.5" />
                TXT
              </a>
            )}
          </div>
        )}
      </div>

      {errorMsg && (
        <div role="alert" className="mb-5 px-5 py-3.5 lux-panel border-amber-500/50 flex items-start justify-between gap-3 text-xs">
          <div className="flex items-start gap-2.5">
            <AlertTriangle className="w-4 h-4 text-amber-400 shrink-0 mt-0.5" />
            <span className="lux-text">{errorMsg}</span>
          </div>
          <button type="button" onClick={() => setErrorMsg(null)} className="lux-muted"><X className="w-4 h-4" /></button>
        </div>
      )}

      {/* Upload Dropzone & Controls */}
      <section className="lux-panel p-6 sm:p-8 mb-6">
        <div
          onDragOver={(e) => {
            e.preventDefault();
            setDragOver(true);
          }}
          onDragLeave={() => setDragOver(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDragOver(false);
            const f = e.dataTransfer.files?.[0];
            if (f) validateAndSet(f);
          }}
          onClick={() => !uploading && fileInputRef.current?.click()}
          className={`p-8 border border-dashed flex flex-col items-center justify-center text-center cursor-pointer transition-colors ${
            dragOver ? "border-[var(--accent)] bg-[var(--accent-soft)]" : "lux-border"
          }`}
        >
          <input
            ref={fileInputRef}
            type="file"
            accept=".pdf,.docx,.txt"
            className="hidden"
            onChange={(e) => {
              const f = e.target.files?.[0];
              if (f) validateAndSet(f);
            }}
          />
          <Upload className="w-6 h-6 lux-accent mb-3" strokeWidth={1.4} />
          <div className="font-serif text-2xl mb-1">
            {selectedFile ? selectedFile.name : "Drop PDF, DOCX, or TXT file here"}
          </div>
          <div className="text-xs lux-muted">
            {selectedFile
              ? `${(selectedFile.size / 1024).toFixed(1)} KB · Click to choose a different file`
              : "Supports PDF, DOCX, and TXT up to 20 MB · Preserves headings, paragraphs & tables where possible"}
          </div>
        </div>

        {(uploading || activeJob) && (
          <div className="mt-4">
            <div className="flex items-center justify-between text-[11px] lux-subtle mb-1.5">
              <span>
                {uploading
                  ? "Uploading & translating segments…"
                  : `Status: ${activeJob?.status} · ${meta.segment_count || 0} segment(s) · Engine: ${activeJob?.provider_slug || "—"}`}
              </span>
              <span className="tabular-nums">{uploading ? uploadProgress : activeJob?.progress}%</span>
            </div>
            <div className="w-full h-1.5 bg-[var(--border-hairline)] overflow-hidden">
              <div
                className="h-full transition-all"
                style={{ width: `${uploading ? uploadProgress : activeJob?.progress || 0}%`, backgroundColor: "var(--accent)" }}
              />
            </div>
          </div>
        )}

        <div className="mt-5 flex flex-wrap items-center justify-between gap-3">
          <div className="text-[11px] lux-subtle">
            Uploaded files are automatically purged after 24 hours.
          </div>
          <div className="flex items-center gap-2.5">
            {uploading && (
              <button
                type="button"
                onClick={handleCancel}
                className="lux-btn-ghost h-10 px-5 rounded-[2px] text-xs uppercase tracking-[0.14em]"
              >
                Cancel
              </button>
            )}
            <button
              type="button"
              onClick={handleTranslateDocument}
              disabled={!selectedFile || uploading}
              className="lux-btn-gold h-10 px-7 rounded-[2px] text-xs font-semibold uppercase tracking-[0.16em]"
            >
              {uploading ? "Translating…" : "Translate Document"}
            </button>
          </div>
        </div>

        <DetectedLanguageBadge
          detecting={detecting}
          detectedCode={detectedMeta?.code || activeJob?.detected_source_language || null}
          detectedName={detectedMeta?.name}
          confidence={detectedMeta?.confidence}
          error={detectError}
          emptyHint="Upload a document to automatically detect its source language."
        />
      </section>

      {/* Warnings */}
      {warnings.length > 0 && (
        <div className="mb-5 px-5 py-3.5 lux-panel border-amber-500/40 text-xs space-y-1">
          {warnings.map((w, idx) => (
            <div key={idx} className="text-amber-300/90 flex gap-2">
              <AlertTriangle className="w-3.5 h-3.5 shrink-0 mt-0.5" />
              <span>{w}</span>
            </div>
          ))}
        </div>
      )}

      {/* Side-by-Side Document Preview */}
      {segments.length > 0 ? (
        <section className="lux-panel overflow-hidden flex-1">
          <div className="grid grid-cols-1 lg:grid-cols-2 border-b lux-border bg-[var(--bg-rail)] text-[10px] uppercase tracking-[0.18em]">
            <div className="px-6 py-3 lux-subtle">Original Document</div>
            <div className="px-6 py-3 lux-accent lg:border-l lux-border">
              Translated ({targetLang?.display_name || targetCode})
            </div>
          </div>
          <div className="divide-y lux-border max-h-[520px] overflow-y-auto">
            {segments.map((seg, i) => (
              <div key={i} className="grid grid-cols-1 lg:grid-cols-2">
                <div
                  className={`px-6 py-4 text-sm lux-muted leading-relaxed whitespace-pre-wrap ${
                    seg.kind === "heading" ? "font-serif text-lg lux-text" : ""
                  }`}
                >
                  {seg.original}
                </div>
                <div
                  dir={targetLang?.direction || "auto"}
                  className={`px-6 py-4 text-sm lux-text leading-relaxed lg:border-l lux-border whitespace-pre-wrap ${
                    seg.kind === "heading" ? "font-serif text-lg lux-accent" : ""
                  }`}
                >
                  {seg.translated}
                </div>
              </div>
            ))}
          </div>
        </section>
      ) : (
        !uploading && (
          <div className="lux-panel p-12 text-center lux-subtle text-xs flex-1 flex flex-col items-center justify-center">
            <FileText className="w-7 h-7 mb-3 opacity-60" strokeWidth={1.3} />
            Upload a document above to view its side-by-side original and translated preview.
          </div>
        )
      )}

      <CapabilityStrip activeFeature="document" />
    </div>
  );
}
