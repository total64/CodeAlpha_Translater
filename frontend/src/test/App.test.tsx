import React from "react";
import { describe, expect, it, vi, beforeEach, afterEach } from "vitest";
import { cleanup, render, screen, fireEvent, waitFor } from "@testing-library/react";
import App from "../App";
import { api } from "../lib/api";

vi.mock("../lib/api", () => ({
  api: {
    get: vi.fn((url: string) => {
      if (url === "/languages") {
        return Promise.resolve({
          data: [
            {
              id: "1",
              code: "en",
              display_name: "English",
              native_name: "English",
              script: "Latin",
              direction: "ltr",
              aliases: [],
              quality_status: "unverified",
              capabilities: { text: true, detect: true, document: true, ocr: true, stt: false, tts: true, conversation: false },
              providers: ["google_web"],
            },
            {
              id: "2",
              code: "fr",
              display_name: "French",
              native_name: "Français",
              script: "Latin",
              direction: "ltr",
              aliases: [],
              quality_status: "unverified",
              capabilities: { text: true, detect: true, document: true, ocr: true, stt: false, tts: true, conversation: false },
              providers: ["google_web"],
            },
          ],
        });
      }
      if (url === "/health") {
        return Promise.resolve({
          data: { status: "ok", version: "2.0.0", database: "connected", catalogue_languages: 237, enabled_providers: ["google_web"], live_translation_ready: true },
        });
      }
      if (url === "/capabilities") {
        return Promise.resolve({
          data: { source_language: "auto", target_language: "fr", feature: "text", available: true, providers: ["google_web"] },
        });
      }
      return Promise.resolve({ data: {} });
    }),
    post: vi.fn(),
  },
  extractApiError: (e: any) => ({
    code: e?.response?.data?.error?.code || "ERROR",
    message: e?.response?.data?.error?.message || String(e),
  }),
}));

describe("AbayaAI Four-Mode Workspace", () => {
  it("renders four modes only in sidebar without history, auth, or glossary links", async () => {
    render(<App />);
    expect(await screen.findByRole("heading", { name: /Text translation/i })).toBeInTheDocument();
    expect(screen.queryByRole("tablist")).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: /^Text$/i })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /^Document$/i })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /^Image$/i })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /^Audio$/i })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /history/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /glossary/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /sign in/i })).not.toBeInTheDocument();
  });

  it("navigates across Document, Image, Audio, and toggles theme", async () => {
    render(<App />);
    fireEvent.click(screen.getByRole("link", { name: /^Document$/i }));
    expect(await screen.findByRole("heading", { name: /Document translation/i })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("link", { name: /^Image$/i }));
    expect(await screen.findByRole("heading", { name: /Image translation/i })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("link", { name: /^Audio$/i }));
    expect(await screen.findByRole("heading", { name: /Audio translation/i })).toBeInTheDocument();

    const toggle = screen.getByRole("button", { name: /Toggle color theme/i });
    expect(document.documentElement.classList.contains("dark")).toBe(true);
    fireEvent.click(toggle);
    expect(document.documentElement.classList.contains("light")).toBe(true);
  });

  it("renders top navbar and toggles sidebar expand/collapse", async () => {
    render(<App />);
    expect(screen.getByText("AbayaAI")).toBeInTheDocument();
    expect(screen.getByText("190+ Languages")).toBeInTheDocument();
    expect(screen.getByText("Help")).toBeInTheDocument();

    const sidebarToggle = screen.getByRole("button", { name: /Collapse sidebar/i });
    expect(sidebarToggle).toHaveAttribute("aria-expanded", "true");
    fireEvent.click(sidebarToggle);
    expect(screen.getByRole("button", { name: /Expand sidebar/i })).toHaveAttribute("aria-expanded", "false");
  });

  describe("Image Translation Take Photo", () => {
    const origMediaDevices = navigator.mediaDevices;
    const origCreateObjectURL = URL.createObjectURL;
    const origRevokeObjectURL = URL.revokeObjectURL;

    beforeEach(() => {
      URL.createObjectURL = vi.fn(() => "blob:mock-photo-url");
      URL.revokeObjectURL = vi.fn();
      vi.mocked(api.post).mockResolvedValue({
        data: { language_code: "en", language_name: "English", confidence: 0.99 },
      } as any);
    });

    afterEach(() => {
      cleanup();
      Object.defineProperty(navigator, "mediaDevices", {
        value: origMediaDevices,
        configurable: true,
        writable: true,
      });
      URL.createObjectURL = origCreateObjectURL;
      URL.revokeObjectURL = origRevokeObjectURL;
      vi.restoreAllMocks();
    });

    it("handles camera permission denial gracefully", async () => {
      const deniedErr = new DOMException("Permission denied", "NotAllowedError");
      Object.defineProperty(navigator, "mediaDevices", {
        value: { getUserMedia: vi.fn().mockRejectedValue(deniedErr) },
        configurable: true,
        writable: true,
      });

      render(<App />);
      fireEvent.click(screen.getByRole("link", { name: /^Image$/i }));
      fireEvent.click(await screen.findByRole("button", { name: /Take Photo/i }));

      expect(await screen.findByRole("dialog")).toBeInTheDocument();
      expect(await screen.findByText(/Camera permission was denied/i)).toBeInTheDocument();
    });

    it("captures, previews, retakes, confirms photo and stops camera tracks", async () => {
      const stopTrack = vi.fn();
      const mockStream = { getTracks: () => [{ stop: stopTrack }] } as unknown as MediaStream;
      const getUserMedia = vi.fn().mockResolvedValue(mockStream);
      Object.defineProperty(navigator, "mediaDevices", {
        value: {
          getUserMedia,
          enumerateDevices: vi.fn().mockResolvedValue([{ kind: "videoinput" }, { kind: "videoinput" }]),
        },
        configurable: true,
        writable: true,
      });

      // Mock video dimensions & canvas capture in jsdom
      Object.defineProperty(HTMLVideoElement.prototype, "videoWidth", { value: 640, configurable: true });
      Object.defineProperty(HTMLVideoElement.prototype, "videoHeight", { value: 480, configurable: true });
      HTMLMediaElement.prototype.play = vi.fn().mockResolvedValue(undefined);
      HTMLCanvasElement.prototype.getContext = vi.fn(() => ({ drawImage: vi.fn() })) as any;
      HTMLCanvasElement.prototype.toBlob = vi.fn((cb) => cb(new Blob(["jpeg"], { type: "image/jpeg" }))) as any;

      render(<App />);
      fireEvent.click(screen.getByRole("link", { name: /^Image$/i }));
      fireEvent.click(await screen.findByRole("button", { name: /Take Photo/i }));

      const video = document.querySelector("video")!;
      fireEvent.loadedMetadata(video);

      const captureBtn = await screen.findByRole("button", { name: /Capture Photo/i });
      await waitFor(() => expect(captureBtn).not.toBeDisabled());
      fireEvent.click(captureBtn);

      // Camera tracks stop while reviewing captured photo
      expect(await screen.findByAltText(/Captured photo preview/i)).toBeInTheDocument();
      expect(stopTrack).toHaveBeenCalledTimes(1);

      // Retake restarts camera
      fireEvent.click(screen.getByRole("button", { name: /Retake/i }));
      expect(getUserMedia).toHaveBeenCalledTimes(2);
      fireEvent.loadedMetadata(document.querySelector("video")!);
      await waitFor(() => expect(screen.getByRole("button", { name: /Capture Photo/i })).not.toBeDisabled());
      fireEvent.click(screen.getByRole("button", { name: /Capture Photo/i }));

      // Confirm passes captured image into existing OCR/detect workflow
      fireEvent.click(await screen.findByRole("button", { name: /Use Photo/i }));
      await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
      expect(api.post).toHaveBeenCalledWith(
        "/detect/image",
        expect.any(FormData),
        expect.any(Object)
      );
      expect(screen.getByRole("button", { name: /Extract & Translate/i })).not.toBeDisabled();
    });

    it("stops camera stream when user closes modal or leaves the page", async () => {
      const stopTrack = vi.fn();
      const mockStream = { getTracks: () => [{ stop: stopTrack }] } as unknown as MediaStream;
      Object.defineProperty(navigator, "mediaDevices", {
        value: { getUserMedia: vi.fn().mockResolvedValue(mockStream) },
        configurable: true,
        writable: true,
      });
      HTMLMediaElement.prototype.play = vi.fn().mockResolvedValue(undefined);

      const { unmount } = render(<App />);
      fireEvent.click(screen.getByRole("link", { name: /^Image$/i }));
      fireEvent.click(await screen.findByRole("button", { name: /Take Photo/i }));
      await screen.findByRole("button", { name: /Capture Photo/i });

      // Closing modal stops stream
      fireEvent.click(screen.getByRole("button", { name: /Close camera/i }));
      expect(stopTrack).toHaveBeenCalledTimes(1);

      // Opening again and leaving/unmounting stops stream
      fireEvent.click(screen.getByRole("button", { name: /Take Photo/i }));
      await screen.findByRole("button", { name: /Capture Photo/i });
      unmount();
      expect(stopTrack).toHaveBeenCalledTimes(2);
    });
  });

  describe("Text Translation Paste Button", () => {
    const origClipboard = navigator.clipboard;

    afterEach(() => {
      cleanup();
      Object.defineProperty(navigator, "clipboard", {
        value: origClipboard,
        configurable: true,
        writable: true,
      });
      vi.restoreAllMocks();
    });

    it("pastes clipboard text into the source input and enables Translate", async () => {
      const readText = vi.fn().mockResolvedValue("Hello from clipboard");
      Object.defineProperty(navigator, "clipboard", {
        value: { readText, writeText: vi.fn() },
        configurable: true,
        writable: true,
      });

      render(<App />);
      fireEvent.click(screen.getByRole("link", { name: /^Text$/i }));
      const pasteBtn = await screen.findByRole("button", { name: /^Paste$/i });
      fireEvent.click(pasteBtn);

      await waitFor(() => {
        expect(screen.getByLabelText(/Source text to translate/i)).toHaveValue("Hello from clipboard");
      });
      expect(screen.getByRole("button", { name: /^Translate$/i })).not.toBeDisabled();
    });

    it("shows a helpful error toast when clipboard permission is denied", async () => {
      const readText = vi.fn().mockRejectedValue(new DOMException("Denied", "NotAllowedError"));
      Object.defineProperty(navigator, "clipboard", {
        value: { readText, writeText: vi.fn() },
        configurable: true,
        writable: true,
      });

      render(<App />);
      fireEvent.click(screen.getByRole("link", { name: /^Text$/i }));
      fireEvent.click(await screen.findByRole("button", { name: /^Paste$/i }));

      expect(await screen.findByText(/Clipboard access denied/i)).toBeInTheDocument();
    });
  });

  describe("Text-to-Speech Honest Fallback Handling", () => {
    const origSpeechSynth = window.speechSynthesis;

    afterEach(() => {
      cleanup();
      Object.defineProperty(window, "speechSynthesis", {
        value: origSpeechSynth,
        configurable: true,
        writable: true,
      });
      (globalThis as any).SpeechSynthesisUtterance = undefined;
      vi.restoreAllMocks();
    });

    it("refuses to use an unrelated English browser voice when backend TTS is unsupported", async () => {
      const speak = vi.fn();
      const cancel = vi.fn();
      Object.defineProperty(window, "speechSynthesis", {
        value: {
          getVoices: () => [{ lang: "en-US", name: "English Default" }],
          speak,
          cancel,
        },
        configurable: true,
        writable: true,
      });

      vi.mocked(api.post).mockImplementation((url: string) => {
        if (url === "/detect") {
          return Promise.resolve({ data: { language_code: "en", language_name: "English", confidence: 0.99 } }) as any;
        }
        if (url === "/translate/text") {
          return Promise.resolve({
            data: {
              request_id: "req_1",
              status: "completed",
              source_language: "en",
              detected_source_language: "en",
              detected_confidence: 0.99,
              target_language: "fr",
              translation: "Bonjour le monde",
              provider: "google_web",
              latency_ms: 42,
              machine_generated: true,
            },
          }) as any;
        }
        if (url === "/speech/synthesize-url") {
          return Promise.reject({
            response: {
              data: {
                error: {
                  code: "TTS_LANGUAGE_UNSUPPORTED",
                  message: "Neural text-to-speech is not currently supported for 'fr'.",
                },
              },
            },
          });
        }
        return Promise.resolve({ data: {} }) as any;
      });

      render(<App />);
      fireEvent.click(screen.getByRole("link", { name: /^Text$/i }));
      const textarea = await screen.findByLabelText(/Source text to translate/i);
      fireEvent.change(textarea, { target: { value: "Hello world" } });
      fireEvent.click(screen.getByRole("button", { name: /^Translate$/i }));

      expect(await screen.findByText("Bonjour le monde")).toBeInTheDocument();
      fireEvent.click(screen.getByRole("button", { name: /Listen/i }));

      expect(await screen.findByText(/No unrelated fallback voice was used/i)).toBeInTheDocument();
      expect(speak).not.toHaveBeenCalled();
    });

    it("uses browser voice only when it genuinely matches the target language", async () => {
      const speak = vi.fn();
      const cancel = vi.fn();
      const frVoice = { lang: "fr-FR", name: "French Native" };
      Object.defineProperty(window, "speechSynthesis", {
        value: {
          getVoices: () => [{ lang: "en-US", name: "English Default" }, frVoice],
          speak,
          cancel,
        },
        configurable: true,
        writable: true,
      });
      (globalThis as any).SpeechSynthesisUtterance = class {
        text: string;
        lang = "";
        voice: any = null;
        onend: any = null;
        onerror: any = null;
        constructor(t: string) {
          this.text = t;
        }
      };

      vi.mocked(api.post).mockImplementation((url: string) => {
        if (url === "/detect") {
          return Promise.resolve({ data: { language_code: "en", language_name: "English", confidence: 0.99 } }) as any;
        }
        if (url === "/translate/text") {
          return Promise.resolve({
            data: {
              request_id: "req_2",
              status: "completed",
              source_language: "en",
              detected_source_language: "en",
              detected_confidence: 0.99,
              target_language: "fr",
              translation: "Bonjour le monde",
              provider: "google_web",
              latency_ms: 42,
              machine_generated: true,
            },
          }) as any;
        }
        if (url === "/speech/synthesize-url") {
          return Promise.reject({
            response: {
              data: { error: { code: "TTS_LANGUAGE_UNSUPPORTED", message: "Unavailable" } },
            },
          });
        }
        return Promise.resolve({ data: {} }) as any;
      });

      render(<App />);
      fireEvent.click(screen.getByRole("link", { name: /^Text$/i }));
      const textarea = await screen.findByLabelText(/Source text to translate/i);
      fireEvent.change(textarea, { target: { value: "Hello world" } });
      fireEvent.click(screen.getByRole("button", { name: /^Translate$/i }));

      expect(await screen.findByText("Bonjour le monde")).toBeInTheDocument();
      fireEvent.click(screen.getByRole("button", { name: /Listen/i }));

      await waitFor(() => expect(speak).toHaveBeenCalledTimes(1));
      expect(speak.mock.calls[0][0].voice).toBe(frVoice);
      expect(speak.mock.calls[0][0].lang).toBe("fr-FR");
    });
  });
});
