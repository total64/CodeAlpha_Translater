# Privacy, Data Retention & Responsible AI

## Core Privacy Principles

1. **No anonymous storage by default:** Anonymous requests to `/api/v1/translate` and `/api/v1/detect` return results directly and **do not** store source or translated text in the database.
2. **User-controlled history:** Authenticated users explicitly control `save_history` in **Settings**. Users may inspect, export, delete individual history entries, or clear their entire history at any time.
3. **No content in logs:** Operational logs store request IDs, route names, status codes, provider IDs, character counts, and latency — never raw user source or translated text.
4. **Temporary file expiry:** Uploaded documents and images are written under isolated UUID filenames outside public web roots, validated by type and byte size, and automatically purged after `UPLOAD_EXPIRY_HOURS` (default 24h) or immediately on user request.
5. **External provider transparency:** When a request is processed by an external translation, OCR, or speech provider, the API returns the normalized `provider` identifier and UI displays a notice reminding users that content was routed via that configured backend provider.
6. **Account deletion:** Users can permanently delete their account and cascading data (history, favorites, glossaries, preferences, uploaded file records) from **Settings → Security & Account**.

## Responsible Translation Notice

- Machine translation output is automatically generated and may miss nuance, idioms, dialectal variation, or domain-specific terminology.
- Translations must **not** be represented as certified legal, medical, immigration, or safety-critical advice.
- The UI exposes a feedback button on every translation result so users can report inaccuracies, terminology errors, or harmful outputs for administrator review.
