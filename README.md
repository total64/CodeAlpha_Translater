# Global Multilingual Translation Platform — LangBridge Global v2.0

A streamlined, **four-mode** international translation platform powered by **one shared, provider-independent backend translation engine**.

## Four Translation Modes

1. **Text Translation** (`/translate`) — Live auto-detection, searchable **237-language** BCP 47 catalogue (15 RTL), swap, clear, copy, share, TXT export, and real **neural TTS playback** (`edge-tts`).
2. **Document Translation** (`/documents`) — Drag-and-drop PDF, DOCX, and TXT uploads, structured heading/paragraph/table extraction, batched translation through the shared engine, cancel support, warnings, side-by-side preview, and downloadable **PDF, DOCX, and TXT** outputs.
3. **Image Translation** (`/images`) — Drag-and-drop JPG, JPEG, PNG, and WEBP uploads, real OCR with bounding boxes (RapidOCR / Tesseract / Google Vision), shared translation per region, and two views: **Extracted Translation** (copy/download TXT) & **Translated Image** side-by-side overlay (download **PNG** or **JPG** without modifying the original).
4. **Audio Translation** (`/audio`) — Audio file upload (MP3, WAV, M4A, WEBM, OGG, FLAC) or live microphone recording with playback before submit, speech-to-text transcription, shared translation, and three distinct output sections: **Original Audio & Transcript**, **Translated Text** (copy/TXT), and **Translated Audio** (real neural MP3 player + download).

Plus **About**, **Settings** (live engine status & 237-language capability matrix), and **Theme Toggle** (Obsidian & Gold dark / Alabaster & Bronze light).

## Quick Start

```powershell
# Terminal 1 — Backend (http://localhost:8000/api/v1/docs)
cd backend
python -m pip install -r requirements.txt
python -m uvicorn app.main:app --reload --port 8000

# Terminal 2 — Frontend (http://localhost:5173)
cd frontend
npm install
npm run dev
```

Live translations work **immediately out of the box** via the zero-key `google_web` adapter (`mymemory` fallback) and real **Microsoft Edge neural TTS (`edge-tts`)**. For production SLA / enterprise DPA workloads, configure `GOOGLE_CLOUD_TRANSLATE_ENABLED`, `AZURE_TRANSLATOR_ENABLED`, `DEEPL_ENABLED`, `AMAZON_TRANSLATE_ENABLED`, or `LIBRETRANSLATE_ENABLED` in `.env` — commercial adapters automatically take higher routing priority.

## API Endpoints

- `POST /api/v1/translate/text` (alias `POST /api/v1/translate`)
- `POST /api/v1/translate/document` (alias `POST /api/v1/documents/translate`)
- `GET /api/v1/documents/jobs/{job_id}/download/{txt|docx|pdf}`
- `POST /api/v1/translate/image` (alias `POST /api/v1/images/translate`)
- `GET /api/v1/images/files/{file_id}?download=true`
- `POST /api/v1/translate/audio` (alias `POST /api/v1/speech/translate`)
- `POST /api/v1/speech/transcribe` · `POST /api/v1/speech/synthesize` · `POST /api/v1/speech/synthesize-url`
- `GET /api/v1/speech/audio/{file_id}?download=true` · `GET /api/v1/speech/voices`
- `GET /api/v1/translate/jobs/{job_id}` · `DELETE /api/v1/documents/jobs/{job_id}`
- `GET /api/v1/languages` · `GET /api/v1/languages/capabilities`
- `GET /api/v1/health` · `GET /api/v1/docs`

## Tests

```powershell
cd backend && python -m pytest -v
cd frontend && npm test && npm run build
```
