# Development Checklist — Four-Mode Global Translation Platform

- [x] **Phase 1: Inspect & Reuse** — Audited existing FastAPI + React codebase and preserved modular architecture & 237-language BCP 47 catalogue.
- [x] **Phase 2: Shared Engine & Live Translation Fix** — Added `GoogleWebTranslateAdapter` (`google_web`) + `mymemory` fallback enabled out of the box (resolves `PROVIDER_NOT_CONFIGURED`). Commercial adapters (`google_cloud`, `azure`, `deepl`, `amazon`, `libretranslate`) keep higher routing priority when configured.
- [x] **Phase 3: Text Translation** — Typing/pasting, auto-detect + confidence, swap, clear, copy, share, TXT download, real neural TTS playback (`edge-tts` with browser fallback).
- [x] **Phase 4: Document Translation** — PDF, DOCX, TXT extraction (headings, paragraphs, tables), batched translation via shared engine, cancel support, warnings, side-by-side preview, reconstructed **PDF, DOCX, and TXT** downloads.
- [x] **Phase 5: Image Translation** — JPG, JPEG, PNG, WEBP upload, real OCR (`rapidocr-onnxruntime`, Tesseract, Google Vision) with bounding boxes & confidence warnings, shared translation per region, dual output views (**Extracted Translation** & **Translated Image** overlay PNG/JPG preserving original).
- [x] **Phase 6: Audio Translation** — Audio file upload + live microphone recording with playback before submit, STT (`openai_whisper` / `SpeechRecognition` WAV/FLAC / browser Web Speech API), shared translation, **3-section output** with real **neural TTS MP3** player & download.
- [x] **Phase 7: Streamlined UI** — Removed History, Create Account/Auth, Glossaries, and Admin from navigation/routes; kept **Text**, **Document**, **Image**, **Audio**, **About**, **Settings**, and **Theme Toggle**.
- [x] **Phase 8: Progress, Validation & Error Handling** — MIME/extension/size checks, path-traversal protection, upload progress bars, cancel (`AbortController`), structured error banners, zero fabricated results.
- [x] **Phase 9: Automated & Live Tests** — Backend Pytest (`13/13 passed`), Frontend Vitest (`2/2 passed`), Frontend TypeScript + Vite build (`dist/assets/index-B-jK15ea.js 334.16 kB`), live end-to-end translation & TTS verified.
- [x] **Phase 10: Documentation & Config** — Updated `README.md`, `.env.example`, `backend/requirements.txt`, and `CHECKLIST.md`.
