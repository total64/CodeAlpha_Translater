import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  Camera,
  Check,
  Copy,
  Download,
  Image as ImageIcon,
  Loader2,
  RefreshCw,
  RotateCcw,
  SwitchCamera,
  Upload,
  X,
} from "lucide-react";
import { LanguageBar } from "../components/LanguageBar";
import { CapabilityStrip } from "../components/CapabilityStrip";
import { DetectedLanguageBadge } from "../components/DetectedLanguageBadge";
import { useWorkspace } from "../contexts/WorkspaceContext";
import { useToast } from "../contexts/ToastContext";
import { api, extractApiError } from "../lib/api";

interface OcrResult {
  filename: string;
  ocr_engine: string;
  extracted_text: string;
  translated_text: string;
  regions: Array<{ original: string; translated: string; bbox: number[]; confidence?: number | null }>;
  detected_source_language?: string | null;
  target_language: string;
  provider?: string | null;
  original_image_url?: string | null;
  translated_image_png_url?: string | null;
  translated_image_jpg_url?: string | null;
  warnings?: string[];
}

type CameraStatus = "idle" | "requesting" | "live" | "captured" | "error";

function getCameraErrorMessage(err: unknown): string {
  if (typeof window !== "undefined" && window.isSecureContext === false) {
    return "Camera access requires a secure connection (HTTPS or localhost). You can upload an image instead.";
  }
  const name = err instanceof Error ? err.name : (err as { name?: string })?.name;
  switch (name) {
    case "NotAllowedError":
    case "PermissionDeniedError":
      return "Camera permission was denied. Please allow camera access in your browser settings and try again, or use Upload Image.";
    case "NotFoundError":
    case "DevicesNotFoundError":
      return "No camera was found on this device. Please use Upload Image instead.";
    case "NotReadableError":
    case "TrackStartError":
      return "Your camera is currently in use by another application or tab. Close it and try again.";
    case "OverconstrainedError":
    case "ConstraintNotSatisfiedError":
      return "The selected camera does not support the requested settings. Please try switching cameras or uploading an image.";
    case "AbortError":
      return "Camera startup was interrupted. Please try again.";
    case "SecurityError":
      return "Camera access is blocked by browser security settings. Please use Upload Image instead.";
    default:
      return "Unable to access the device camera. Please check permissions or use Upload Image instead.";
  }
}

export function ImagesPage() {
  const { sourceCode, targetCode, targetLang, setActiveDetectedCode } = useWorkspace();
  const { showToast } = useToast();
  const inputRef = useRef<HTMLInputElement>(null);
  const videoRef = useRef<HTMLVideoElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const previewUrlRef = useRef<string | null>(null);
  const capturedUrlRef = useRef<string | null>(null);
  const cameraSessionRef = useRef(0);
  const isMountedRef = useRef(true);

  const [dragOver, setDragOver] = useState(false);
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [loading, setLoading] = useState(false);
  const [uploadPct, setUploadPct] = useState(0);
  const [ocrResult, setOcrResult] = useState<OcrResult | null>(null);
  const [viewMode, setViewMode] = useState<"extracted" | "image">("extracted");
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [detecting, setDetecting] = useState(false);
  const [detectedMeta, setDetectedMeta] = useState<{
    code: string;
    name?: string | null;
    confidence?: number | null;
  } | null>(null);
  const [detectError, setDetectError] = useState<string | null>(null);

  // Camera capture state
  const [cameraOpen, setCameraOpen] = useState(false);
  const [cameraStatus, setCameraStatus] = useState<CameraStatus>("idle");
  const [cameraError, setCameraError] = useState<string | null>(null);
  const [facingMode, setFacingMode] = useState<"environment" | "user">("environment");
  const [hasMultipleCameras, setHasMultipleCameras] = useState(false);
  const [capturedFile, setCapturedFile] = useState<File | null>(null);
  const [capturedPreviewUrl, setCapturedPreviewUrl] = useState<string | null>(null);
  const [videoReady, setVideoReady] = useState(false);

  const stopCameraStream = useCallback(() => {
    const stream = streamRef.current;
    if (stream) {
      stream.getTracks().forEach((track) => track.stop());
      streamRef.current = null;
    }
    if (videoRef.current) {
      videoRef.current.srcObject = null;
    }
    setVideoReady(false);
  }, []);

  const clearCapturedPreview = useCallback(() => {
    if (capturedUrlRef.current) {
      URL.revokeObjectURL(capturedUrlRef.current);
      capturedUrlRef.current = null;
    }
    setCapturedPreviewUrl(null);
    setCapturedFile(null);
  }, []);

  const closeCamera = useCallback(() => {
    cameraSessionRef.current += 1;
    stopCameraStream();
    clearCapturedPreview();
    setCameraError(null);
    setCameraStatus("idle");
    setCameraOpen(false);
  }, [clearCapturedPreview, stopCameraStream]);

  const startCamera = useCallback(
    async (mode: "environment" | "user") => {
      const sessionId = ++cameraSessionRef.current;
      stopCameraStream();
      clearCapturedPreview();
      setCameraError(null);
      setCameraStatus("requesting");

      if (typeof navigator === "undefined" || !navigator.mediaDevices?.getUserMedia) {
        setCameraStatus("error");
        setCameraError(
          typeof window !== "undefined" && window.isSecureContext === false
            ? "Camera access requires a secure connection (HTTPS or localhost). You can upload an image instead."
            : "Your browser does not support live camera capture. Please use Upload Image instead."
        );
        return;
      }

      let stream: MediaStream;
      try {
        try {
          stream = await navigator.mediaDevices.getUserMedia({
            video: {
              facingMode: { ideal: mode },
              width: { ideal: 1920 },
              height: { ideal: 1080 },
            },
            audio: false,
          });
        } catch (firstErr) {
          const errName = firstErr instanceof Error ? firstErr.name : "";
          if (errName === "OverconstrainedError" || errName === "ConstraintNotSatisfiedError") {
            stream = await navigator.mediaDevices.getUserMedia({ video: true, audio: false });
          } else {
            throw firstErr;
          }
        }
      } catch (err) {
        if (!isMountedRef.current || sessionId !== cameraSessionRef.current) return;
        setCameraStatus("error");
        setCameraError(getCameraErrorMessage(err));
        return;
      }

      // If user closed modal or left page while permission prompt was open, stop immediately
      if (!isMountedRef.current || sessionId !== cameraSessionRef.current) {
        stream.getTracks().forEach((track) => track.stop());
        return;
      }

      streamRef.current = stream;
      setCameraStatus("live");

      // Check whether device exposes multiple video inputs (e.g., front + rear on mobile)
      if (navigator.mediaDevices.enumerateDevices) {
        try {
          const devices = await navigator.mediaDevices.enumerateDevices();
          if (isMountedRef.current && sessionId === cameraSessionRef.current) {
            const videoInputs = devices.filter((d) => d.kind === "videoinput");
            setHasMultipleCameras(videoInputs.length > 1);
          }
        } catch {
          // Ignore enumeration failure
        }
      }
    },
    [clearCapturedPreview, stopCameraStream]
  );

  // Attach active MediaStream to <video> whenever live preview is mounted
  useEffect(() => {
    const video = videoRef.current;
    const stream = streamRef.current;
    if (cameraOpen && cameraStatus === "live" && video && stream) {
      if (video.srcObject !== stream) {
        video.srcObject = stream;
      }
      if (video.readyState >= 1) {
        setVideoReady(true);
      }
      const playPromise = video.play();
      if (playPromise && typeof playPromise.catch === "function") {
        playPromise.catch(() => {
          // Autoplay rejection is rare for muted playsInline video; user interaction fallback
        });
      }
    }
  }, [cameraOpen, cameraStatus]);

  // Close camera on Escape key
  useEffect(() => {
    if (!cameraOpen) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") closeCamera();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [cameraOpen, closeCamera]);

  // Ensure camera stream and object URLs are always cleaned up on unmount / route leave
  useEffect(() => {
    isMountedRef.current = true;
    return () => {
      isMountedRef.current = false;
      cameraSessionRef.current += 1;
      stopCameraStream();
      if (capturedUrlRef.current) {
        URL.revokeObjectURL(capturedUrlRef.current);
        capturedUrlRef.current = null;
      }
      if (previewUrlRef.current) {
        URL.revokeObjectURL(previewUrlRef.current);
        previewUrlRef.current = null;
      }
    };
  }, [stopCameraStream]);

  const handleOpenCamera = () => {
    setErrorMsg(null);
    setCameraOpen(true);
    void startCamera(facingMode);
  };

  const handleSwitchCamera = () => {
    const nextMode = facingMode === "environment" ? "user" : "environment";
    setFacingMode(nextMode);
    void startCamera(nextMode);
  };

  const handleCapturePhoto = () => {
    const video = videoRef.current;
    const canvas = canvasRef.current;
    if (!video || !canvas || !video.videoWidth || !video.videoHeight) {
      setCameraError("Camera preview is not ready yet. Please wait a moment and try again.");
      return;
    }

    canvas.width = video.videoWidth;
    canvas.height = video.videoHeight;
    const ctx = canvas.getContext("2d");
    if (!ctx) {
      setCameraError("Unable to capture frame from camera.");
      return;
    }
    ctx.drawImage(video, 0, 0, canvas.width, canvas.height);

    canvas.toBlob(
      (blob) => {
        if (!isMountedRef.current) return;
        if (!blob) {
          setCameraError("Failed to encode captured photo. Please try again.");
          return;
        }
        const file = new File([blob], `camera_photo_${Date.now()}.jpg`, {
          type: "image/jpeg",
        });
        const url = URL.createObjectURL(file);
        if (capturedUrlRef.current) URL.revokeObjectURL(capturedUrlRef.current);
        capturedUrlRef.current = url;
        setCapturedFile(file);
        setCapturedPreviewUrl(url);
        stopCameraStream();
        setCameraStatus("captured");
      },
      "image/jpeg",
      0.92
    );
  };

  const handleRetakePhoto = () => {
    void startCamera(facingMode);
  };

  const detectImageLanguage = async (file: File) => {
    setDetecting(true);
    setDetectError(null);
    setDetectedMeta(null);
    try {
      const form = new FormData();
      form.append("file", file);
      const res = await api.post("/detect/image", form, {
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
    if (![".jpg", ".jpeg", ".png", ".webp"].includes(ext)) {
      setErrorMsg(`Unsupported image format (${ext}). Use JPG, JPEG, PNG, or WEBP.`);
      return;
    }
    setErrorMsg(null);
    setOcrResult(null);
    setViewMode("extracted");
    setSelectedFile(file);
    if (previewUrlRef.current) URL.revokeObjectURL(previewUrlRef.current);
    const nextUrl = URL.createObjectURL(file);
    previewUrlRef.current = nextUrl;
    setPreviewUrl(nextUrl);
    void detectImageLanguage(file);
  };

  const handleConfirmPhoto = () => {
    if (!capturedFile) return;
    const confirmedFile = capturedFile;
    closeCamera();
    onFilePick(confirmedFile);
    showToast("Photo captured and ready for OCR translation.");
  };

  const handleProcess = async () => {
    if (!selectedFile) return;
    setLoading(true);
    setUploadPct(15);
    setErrorMsg(null);
    const form = new FormData();
    form.append("file", selectedFile);
    form.append("source_language", sourceCode);
    form.append("target_language", targetCode);
    try {
      const res = await api.post<OcrResult>("/translate/image", form, {
        headers: { "Content-Type": "multipart/form-data" },
        onUploadProgress: (evt) => {
          if (evt.total) setUploadPct(Math.max(15, Math.round((evt.loaded / evt.total) * 50)));
        },
      });
      setUploadPct(100);
      setOcrResult(res.data);
      showToast(`OCR extracted ${res.data.regions?.length || 0} region(s) via ${res.data.ocr_engine}.`);
    } catch (err) {
      setErrorMsg(extractApiError(err).message);
    } finally {
      setLoading(false);
    }
  };

  const copyOutput = async () => {
    if (!ocrResult?.translated_text) return;
    await navigator.clipboard.writeText(ocrResult.translated_text);
    showToast("Translated text copied.");
  };

  const downloadTxt = () => {
    if (!ocrResult?.translated_text) return;
    const blob = new Blob([ocrResult.translated_text], { type: "text/plain;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `image_translation_${targetCode}.txt`;
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="flex flex-col flex-1">
      <LanguageBar />

      <div className="mb-8 flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="kicker mb-2.5">Image Mode · OCR &amp; Translated Overlay</p>
          <h1 className="font-serif text-2xl sm:text-[28px] font-bold tracking-tight leading-none">
            Image translation
          </h1>
        </div>

        {/* Two Result Views Toggle */}
        {ocrResult && (
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => setViewMode("extracted")}
              className={`h-9 px-4 text-[11px] uppercase tracking-[0.14em] rounded-[2px] border ${
                viewMode === "extracted" ? "lux-accent border-[var(--accent)] bg-[var(--accent-soft)]" : "lux-muted lux-border"
              }`}
            >
              Extracted Translation
            </button>
            <button
              type="button"
              onClick={() => setViewMode("image")}
              className={`h-9 px-4 text-[11px] uppercase tracking-[0.14em] rounded-[2px] border ${
                viewMode === "image" ? "lux-accent border-[var(--accent)] bg-[var(--accent-soft)]" : "lux-muted lux-border"
              }`}
            >
              Translated Image
            </button>
          </div>
        )}
      </div>

      {errorMsg && (
        <div role="alert" className="mb-5 px-5 py-3.5 lux-panel border-amber-500/50 flex items-start gap-3 text-xs">
          <AlertTriangle className="w-4 h-4 text-amber-400 shrink-0 mt-0.5" />
          <span className="lux-text leading-relaxed">{errorMsg}</span>
        </div>
      )}

      {ocrResult?.warnings && ocrResult.warnings.length > 0 && (
        <div className="mb-5 px-5 py-3 lux-panel border-amber-500/40 text-xs text-amber-300 space-y-1">
          {ocrResult.warnings.map((w, i) => (
            <div key={i}>{w}</div>
          ))}
        </div>
      )}

      {/* Upload & Take Photo Action Bar */}
      <div className="lux-panel p-5 mb-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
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
              if (f) onFilePick(f);
            }}
            onClick={() => inputRef.current?.click()}
            role="button"
            tabIndex={0}
            onKeyDown={(e) => {
              if (e.key === "Enter" || e.key === " ") {
                e.preventDefault();
                inputRef.current?.click();
              }
            }}
            className={`flex items-center gap-3 cursor-pointer px-4 py-2.5 border border-dashed flex-1 min-w-[240px] transition-colors hover:border-[var(--accent)] ${
              dragOver ? "border-[var(--accent)] bg-[var(--accent-soft)]" : "lux-border"
            }`}
          >
            <Upload className="w-4 h-4 lux-accent shrink-0" />
            <span className="text-xs lux-muted truncate">
              {selectedFile
                ? `${selectedFile.name} (${(selectedFile.size / 1024).toFixed(1)} KB)`
                : "Upload Image drop JPG, JPEG, PNG, or WEBP or click to browse"}
            </span>
            <input
              ref={inputRef}
              type="file"
              accept=".jpg,.jpeg,.png,.webp,image/jpeg,image/png,image/webp"
              className="hidden"
              onChange={(e) => {
                const f = e.target.files?.[0];
                if (f) onFilePick(f);
                e.target.value = "";
              }}
            />
          </div>

          <div className="flex flex-wrap items-center gap-2.5 w-full sm:w-auto">
            <button
              type="button"
              onClick={handleOpenCamera}
              disabled={loading}
              className="lux-btn-ghost h-10 px-5 rounded-[2px] text-xs font-medium uppercase tracking-[0.14em] inline-flex items-center justify-center gap-2 flex-1 sm:flex-initial"
            >
              <Camera className="w-4 h-4 lux-accent shrink-0" />
              Take Photo
            </button>

            <button
              type="button"
              onClick={handleProcess}
              disabled={!selectedFile || loading}
              className="lux-btn-gold h-10 px-7 rounded-[2px] text-xs font-semibold uppercase tracking-[0.16em] flex-1 sm:flex-initial"
            >
              {loading ? `Processing (${uploadPct}%)…` : "Extract & Translate"}
            </button>
          </div>
        </div>

        <DetectedLanguageBadge
          detecting={detecting}
          detectedCode={detectedMeta?.code || ocrResult?.detected_source_language || null}
          detectedName={detectedMeta?.name}
          confidence={detectedMeta?.confidence}
          error={detectError}
          emptyHint="Upload an image or take a photo to automatically run OCR and detect its source language."
        />
      </div>

      {/* View A: Extracted Translation OR View B: Translated Image Side-by-Side */}
      {viewMode === "image" && ocrResult ? (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-6 flex-1">
          <section className="lux-panel p-6 flex flex-col gap-4">
            <div className="text-xs uppercase tracking-[0.16em] lux-subtle border-b lux-border pb-3">
              Original Image (Preserved)
            </div>
            <div className="flex-1 flex items-center justify-center bg-[var(--bg-canvas)] border lux-border p-3 min-h-[280px]">
              {(ocrResult.original_image_url || previewUrl) && (
                <img
                  src={ocrResult.original_image_url || previewUrl!}
                  alt="Original uploaded image"
                  className="max-h-[420px] w-auto object-contain"
                />
              )}
            </div>
          </section>

          <section className="lux-panel p-6 flex flex-col gap-4">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b lux-border pb-3">
              <span className="text-xs uppercase tracking-[0.16em] lux-accent">Translated Image Overlay</span>
              <div className="flex items-center gap-2">
                {ocrResult.translated_image_png_url && (
                  <a
                    href={`${ocrResult.translated_image_png_url}?download=true`}
                    className="lux-btn-gold h-8 px-3 rounded-[2px] text-[10px] font-semibold uppercase tracking-[0.14em] inline-flex items-center gap-1"
                  >
                    <Download className="w-3 h-3" /> PNG
                  </a>
                )}
                {ocrResult.translated_image_jpg_url && (
                  <a
                    href={`${ocrResult.translated_image_jpg_url}?download=true`}
                    className="lux-btn-ghost h-8 px-3 rounded-[2px] text-[10px] uppercase tracking-[0.14em] inline-flex items-center gap-1"
                  >
                    <Download className="w-3 h-3" /> JPG
                  </a>
                )}
              </div>
            </div>
            <div className="flex-1 flex items-center justify-center bg-[var(--bg-canvas)] border lux-border p-3 min-h-[280px]">
              {ocrResult.translated_image_png_url ? (
                <img
                  src={ocrResult.translated_image_png_url}
                  alt="Translated image with text overlay"
                  className="max-h-[420px] w-auto object-contain"
                />
              ) : (
                <span className="text-xs lux-subtle">Overlay image unavailable for this upload.</span>
              )}
            </div>
          </section>
        </div>
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-6 flex-1 min-h-[360px]">
          {/* Preview / Original */}
          <section className="lux-panel p-6 sm:p-8 flex flex-col gap-4">
            <div className="text-xs uppercase tracking-[0.16em] lux-subtle border-b lux-border pb-3">
              {ocrResult ? `OCR Original Text (${ocrResult.ocr_engine})` : "Image Preview"}
            </div>
            {ocrResult ? (
              <div className="flex-1 p-4 border lux-border bg-[var(--bg-canvas)] text-sm lux-muted whitespace-pre-wrap leading-relaxed overflow-y-auto">
                {ocrResult.extracted_text || "No text detected."}
              </div>
            ) : (
              <div className="flex-1 flex items-center justify-center bg-[var(--bg-canvas)] border border-dashed lux-border min-h-[240px]">
                {previewUrl ? (
                  <img src={previewUrl} alt="Preview" className="max-h-[300px] w-auto object-contain" />
                ) : (
                  <div className="text-center p-6 lux-subtle text-xs">
                    <ImageIcon className="w-7 h-7 mx-auto mb-3 opacity-60" strokeWidth={1.3} />
                    Upload an image to inspect extracted text and render a translated overlay.
                  </div>
                )}
              </div>
            )}
          </section>

          {/* Translated Text Output */}
          <section className="lux-panel p-6 sm:p-8 flex flex-col gap-4">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b lux-border pb-3">
              <span className="text-xs uppercase tracking-[0.16em] lux-accent">Translated Text</span>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={downloadTxt}
                  disabled={!ocrResult?.translated_text}
                  className="lux-btn-ghost h-8 px-3 rounded-[2px] text-[10px] uppercase tracking-[0.12em] inline-flex items-center gap-1"
                >
                  <Download className="w-3 h-3" /> TXT
                </button>
                <button
                  type="button"
                  onClick={copyOutput}
                  disabled={!ocrResult?.translated_text}
                  className="lux-btn-ghost h-8 px-3 rounded-[2px] text-[10px] uppercase tracking-[0.12em] inline-flex items-center gap-1"
                >
                  <Copy className="w-3 h-3" /> Copy
                </button>
              </div>
            </div>
            <div
              dir={targetLang?.direction || "auto"}
              className="flex-1 font-serif text-2xl sm:text-[28px] leading-snug lux-text whitespace-pre-wrap overflow-y-auto"
            >
              {ocrResult?.translated_text || (
                <span className="italic lux-subtle text-xl">Translated image text will appear here…</span>
              )}
            </div>
          </section>
        </div>
      )}

      <CapabilityStrip activeFeature="ocr" />

      {/* Camera Capture Modal */}
      {cameraOpen && (
        <div
          className="fixed inset-0 z-50 bg-black/75 flex items-center justify-center p-4"
          role="dialog"
          aria-modal="true"
          aria-labelledby="camera-dialog-title"
          onClick={(e) => {
            if (e.target === e.currentTarget) closeCamera();
          }}
        >
          <div className="lux-elevated w-full max-w-2xl flex flex-col shadow-2xl overflow-hidden max-h-[92vh]">
            {/* Modal Header */}
            <div className="px-5 py-4 border-b lux-border flex items-center justify-between gap-3 bg-[var(--bg-rail)]">
              <div className="flex items-center gap-2.5 min-w-0">
                <Camera className="w-4 h-4 lux-accent shrink-0" />
                <div className="min-w-0">
                  <h2 id="camera-dialog-title" className="font-serif text-xl sm:text-2xl leading-none lux-text">
                    Take photo
                  </h2>
                  <p className="text-[11px] lux-subtle mt-1">
                    {cameraStatus === "captured"
                      ? "Review your photo, retake if blurry, or confirm to translate."
                      : "Position text clearly inside the frame and capture."}
                  </p>
                </div>
              </div>

              <div className="flex items-center gap-2 shrink-0">
                {cameraStatus === "live" && hasMultipleCameras && (
                  <button
                    type="button"
                    onClick={handleSwitchCamera}
                    title="Switch camera"
                    aria-label="Switch camera"
                    className="lux-btn-ghost h-9 px-3 rounded-[2px] text-[11px] uppercase tracking-[0.12em] inline-flex items-center gap-1.5"
                  >
                    <SwitchCamera className="w-4 h-4" />
                    <span className="hidden sm:inline">Flip</span>
                  </button>
                )}
                <button
                  type="button"
                  onClick={closeCamera}
                  aria-label="Close camera"
                  className="lux-btn-ghost w-9 h-9 rounded-[2px] flex items-center justify-center"
                >
                  <X className="w-4 h-4" />
                </button>
              </div>
            </div>

            {/* Viewport */}
            <div className="relative bg-black flex-1 min-h-[260px] sm:min-h-[340px] max-h-[62vh] flex items-center justify-center overflow-hidden">
              {cameraStatus === "requesting" && (
                <div className="flex flex-col items-center justify-center gap-3 p-8 text-center text-xs text-ivory/80">
                  <Loader2 className="w-6 h-6 animate-spin lux-accent" />
                  <span>Requesting camera permission…</span>
                </div>
              )}

              {cameraStatus === "error" && (
                <div className="flex flex-col items-center justify-center gap-4 p-8 text-center max-w-md">
                  <AlertTriangle className="w-8 h-8 text-amber-400" />
                  <p className="text-sm text-ivory leading-relaxed">{cameraError}</p>
                  <div className="flex flex-wrap items-center justify-center gap-2.5">
                    <button
                      type="button"
                      onClick={() => void startCamera(facingMode)}
                      className="lux-btn-gold h-9 px-4 rounded-[2px] text-xs font-semibold uppercase tracking-[0.14em] inline-flex items-center gap-1.5"
                    >
                      <RefreshCw className="w-3.5 h-3.5" />
                      Try Again
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        closeCamera();
                        inputRef.current?.click();
                      }}
                      className="lux-btn-ghost h-9 px-4 rounded-[2px] text-xs uppercase tracking-[0.14em] inline-flex items-center gap-1.5 text-ivory border-white/25"
                    >
                      <Upload className="w-3.5 h-3.5" />
                      Upload Image
                    </button>
                  </div>
                </div>
              )}

              <video
                ref={videoRef}
                autoPlay
                playsInline
                muted
                onLoadedMetadata={() => setVideoReady(true)}
                onCanPlay={() => setVideoReady(true)}
                className={`w-full h-full max-h-[62vh] object-contain ${
                  cameraStatus === "live" ? "block" : "hidden"
                }`}
              />

              {cameraStatus === "captured" && capturedPreviewUrl && (
                <img
                  src={capturedPreviewUrl}
                  alt="Captured photo preview"
                  className="w-full h-full max-h-[62vh] object-contain"
                />
              )}

              <canvas ref={canvasRef} className="hidden" />
            </div>

            {/* Inline capture warning if any while live */}
            {cameraStatus === "live" && cameraError && (
              <div className="px-5 py-2.5 border-t lux-border text-xs text-amber-300 bg-[var(--bg-rail)]">
                {cameraError}
              </div>
            )}

            {/* Modal Footer Controls */}
            <div className="px-5 py-4 border-t lux-border flex flex-wrap items-center justify-between gap-3 bg-[var(--bg-rail)]">
              <button
                type="button"
                onClick={closeCamera}
                className="lux-btn-ghost h-10 px-5 rounded-[2px] text-xs uppercase tracking-[0.14em]"
              >
                Cancel
              </button>

              {cameraStatus === "live" && (
                <button
                  type="button"
                  onClick={handleCapturePhoto}
                  disabled={!videoReady}
                  className="lux-btn-gold h-10 px-7 rounded-[2px] text-xs font-semibold uppercase tracking-[0.16em] inline-flex items-center gap-2"
                >
                  <Camera className="w-4 h-4" />
                  Capture Photo
                </button>
              )}

              {cameraStatus === "captured" && (
                <div className="flex items-center gap-2.5">
                  <button
                    type="button"
                    onClick={handleRetakePhoto}
                    className="lux-btn-ghost h-10 px-5 rounded-[2px] text-xs uppercase tracking-[0.14em] inline-flex items-center gap-1.5"
                  >
                    <RotateCcw className="w-3.5 h-3.5" />
                    Retake
                  </button>
                  <button
                    type="button"
                    onClick={handleConfirmPhoto}
                    className="lux-btn-gold h-10 px-6 rounded-[2px] text-xs font-semibold uppercase tracking-[0.16em] inline-flex items-center gap-1.5"
                  >
                    <Check className="w-4 h-4" />
                    Use Photo
                  </button>
                </div>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
