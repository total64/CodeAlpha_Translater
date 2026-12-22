# Architecture Overview — Global Multilingual Translation Platform

## Design Pattern: Modular Monolith

The platform follows a clean modular monolith architecture so every capability (text, detection, documents, OCR/images, speech, conversation, history, glossaries, admin) is strictly separated and ready to scale into independent workers or services without prematurely introducing microservice overhead.

```mermaid
flowchart LR
    UI["React + TypeScript SPA<br/>(Vite + Tailwind)"] -->|HTTPS JSON / Multipart| API["FastAPI Backend (/api/v1)"]
    API --> AUTH["Auth & RBAC<br/>(Argon2 + JWT)"]
    API --> CAT["Language & Capability Registry<br/>(190+ BCP 47 Entries)"]
    API --> ROUTER["Provider Router & Fallback"]
    API --> DB[("PostgreSQL<br/>(SQLite fallback in dev)")]
    API --> QUEUE["Background Jobs<br/>(Celery + Redis / Inline Fallback)"]
    ROUTER --> G["Google Cloud v3 Adapter"]
    ROUTER --> AZ["Azure AI Translator Adapter"]
    ROUTER --> DL["DeepL Adapter"]
    ROUTER --> AM["Amazon Translate Adapter"]
    ROUTER --> LT["LibreTranslate Adapter"]
    ROUTER --> MM["MyMemory Adapter"]
    QUEUE --> DOC["Document Service<br/>(PDF, DOCX, TXT)"]
    QUEUE --> OCR["Image OCR Service<br/>(Tesseract / Cloud Vision)"]
    API --> SP["Speech Service<br/>(STT / TTS)"]
```

## Key Architectural Guarantees

1. **No credentials in the browser:** Frontend only communicates with `/api/v1/*`. Provider keys exist exclusively in backend environment variables.
2. **Dynamic language & capability registry:** `languages`, `language_aliases`, `providers`, `provider_language_capabilities`, and `language_direction_capabilities` are database tables populated by seed catalog + live provider sync (`POST /api/v1/admin/providers/{slug}/sync`).
3. **Direction & modality awareness:** Support is tracked separately for:
   - `text`
   - `detect`
   - `document`
   - `ocr`
   - `stt` (speech-to-text)
   - `tts` (text-to-speech)
   - `conversation`
   And `A -> B` never implicitly implies `B -> A`.
4. **Privacy by default:** Anonymous translation requests do not persist source or translated text. Authenticated users control `save_history` in Settings and can delete individual records or clear all history.
5. **Traceability without content leakage:** Every request receives an `X-Request-ID` header. Structured logs record request ID, endpoint, status, latency, and normalized provider ID — never raw translation text.

## Directory Layout

- `backend/app/core/` — Config, security (Argon2id + JWT), dependencies, rate limiter, structured logging, exceptions.
- `backend/app/database/` — SQLAlchemy 2.0 connection, base, 19 relational models, catalog seed data (195+ BCP 47 global languages).
- `backend/app/providers/` — Base abstract adapter, registry, and concrete adapters (`google_cloud.py`, `azure.py`, `deepl.py`, `amazon.py`, `libretranslate.py`, `mymemory.py`).
- `backend/app/services/` — Business logic services (`auth`, `language`, `provider_router`, `translation`, `history`, `glossary`, `document`, `image`, `speech`, `admin`).
- `backend/app/api/routes/` — Versioned FastAPI routers mounted at `/api/v1`.
- `backend/app/workers/` — Celery app and async job processors with inline thread fallback when Redis is unavailable.
- `backend/migrations/` — Alembic migration environment and baseline migration.
- `frontend/src/` — React 18+ TypeScript SPA with feature-based organization, TanStack Query, React Hook Form + Zod, Tailwind CSS, light/dark themes, RTL/LTR handling, and accessible selectors.
