# Testing Strategy & Verification Report

## Automated Test Suites

### Backend (Pytest)
Run from `backend/`:
```powershell
python -m pytest -v
```
Tests cover:
- Health check & 190+ global language catalogue seeding (`X-Request-ID` header verification).
- Language search by English name, native script (`العربية`), alias (`Bangla`), and RTL filtering.
- Honest `503 PROVIDER_NOT_CONFIGURED` behavior when no external credentials are set.
- Empty input and unknown language code `422` validation.
- Full authentication lifecycle: registration, login, token access, profile update, preferences, favorites, RBAC protection (`401`/`403`).
- Mocked provider translation flow, deterministic glossary enforcement, history search, favorite toggle, and deletion (clearly separated from live provider integration tests).
- Anonymous feedback submission and administrator moderation workflow.

### Frontend (Vitest + React Testing Library)
Run from `frontend/`:
```powershell
npm test
```
Tests cover:
- Landing page render and navigation into the Translation Workspace.
- Obsidian Dark ↔ Alabaster Light theme toggle.

### Live Provider Verification (Manual / Credential-Gated)
Real external provider calls are skipped when API credentials are absent. Once `.env` credentials are configured:
1. Hit `POST /api/v1/admin/providers/{slug}/health`
2. Hit `POST /api/v1/admin/providers/{slug}/sync`
3. Run sample translations across LTR, RTL (`ar`, `he`), CJK (`zh-Hans`, `ja`, `ko`), Ethiopic (`am`), and Indic (`hi`, `bn`) scripts via `POST /api/v1/translate`.
