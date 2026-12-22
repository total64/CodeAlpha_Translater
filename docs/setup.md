# Setup & Deployment Guide

## Local Development (Without Docker)

### 1. Backend (FastAPI)

```powershell
cd backend
python -m pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

- Automatically creates the SQLite dev database (`global_translator.db`) and seeds **196+ global languages**, roles, provider metadata, and system feature flags.
- OpenAPI docs: `http://localhost:8000/api/v1/docs`
- Health check: `http://localhost:8000/api/v1/health`

### 2. Frontend (React + Vite)

```powershell
cd frontend
npm install
npm run dev
```

- Runs on `http://localhost:5173` and proxies `/api` requests to `http://localhost:8000`.

### 3. Configuring Live Translation Providers

Copy `.env.example` to `.env` in the repository root and enable one or more providers:

- **Google Cloud Translation API** (`GOOGLE_CLOUD_TRANSLATE_ENABLED=true` + `GOOGLE_TRANSLATE_API_KEY` for Basic v2, or `GOOGLE_CLOUD_PROJECT_ID` + `GOOGLE_APPLICATION_CREDENTIALS` for Advanced v3)
- **Microsoft Azure AI Translator** (`AZURE_TRANSLATOR_ENABLED=true` + `AZURE_TRANSLATOR_KEY` + `AZURE_TRANSLATOR_REGION`)
- **DeepL API** (`DEEPL_ENABLED=true` + `DEEPL_API_KEY`)
- **Amazon Translate** (`AMAZON_TRANSLATE_ENABLED=true` + AWS credentials)
- **LibreTranslate (Self-Hosted)** (`LIBRETRANSLATE_ENABLED=true` + `LIBRETRANSLATE_URL`)
- **MyMemory Public API** (`MYMEMORY_ENABLED=true`, testing only — do not send sensitive content)

After configuring credentials, restart the backend and run `POST /api/v1/admin/providers/{slug}/sync` (or click **Sync** in `/admin`) to populate live verified language capability rows.

### 4. Production Deployment (Docker Compose + PostgreSQL + Redis)

```bash
cp .env.example .env
# Set strong SECRET_KEY, POSTGRES_PASSWORD, ALLOWED_ORIGINS, and provider keys
docker compose up --build -d
```

Services started: `postgres` (PostgreSQL 16), `redis` (Redis 7), `backend` (FastAPI + Alembic), `worker` (Celery), and `frontend` (Nginx SPA + `/api` reverse proxy).
