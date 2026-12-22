# Language Coverage & Capability Matrix Policy

## Target vs. Verified Coverage

- **Catalogue Target:** 190+ standardized global language entries (BCP 47 / ISO 639-1 / ISO 639-2 / ISO 639-3 with script variants where applicable).
- **Seeded Catalogue:** 196 global languages spanning Africa, the Americas, East/South/Southeast/Central/West Asia, Europe, Oceania, and constructed/classical languages — covering Latin, Arabic, Cyrillic, Devanagari, Bengali, Tamil, Telugu, Kannada, Malayalam, Gujarati, Gurmukhi, Odia, Sinhala, Thai, Lao, Khmer, Myanmar, Ethiopic (Ge'ez), Hebrew, Armenian, Georgian, Greek, Han (Simplified & Traditional), Japanese, Korean, Tibetan, Thaana, Syriac, N'Ko, Tifinagh, Cherokee, Canadian Syllabics, and more.
- **RTL Languages Marked Explicitly:** Arabic (`ar`), Hebrew (`he`), Persian/Farsi (`fa`), Urdu (`ur`), Pashto (`ps`), Uyghur (`ug`), Sindhi (`sd`), Kurdish Sorani (`ckb`), Yiddish (`yi`), Dhivehi (`dv`), Syriac (`syr`), N'Ko (`nqo`).

## Honesty Guarantee

Every language entry carries a separate capability state per modality:

- `text` — Text translation
- `detect` — Automatic source language detection
- `document` — Document translation (PDF, DOCX, TXT)
- `ocr` — Image text extraction (OCR)
- `stt` — Speech-to-text recognition
- `tts` — Text-to-speech synthesis
- `conversation` — Two-way turn-based conversation translation

Seeded languages begin in **`unverified` / `pending_provider`** state until a live translation provider adapter is enabled and synchronized via `POST /api/v1/admin/providers/{slug}/sync`.

- **UI display:** Users can always search and inspect the full 196-language global catalogue and see *why* a language/feature is currently unavailable when no provider is configured for that direction.
- **No fabricated translations:** Requests for unconfigured or unsupported directions return explicit structured HTTP errors (`503 PROVIDER_NOT_CONFIGURED` or `422 UNSUPPORTED_LANGUAGE_PAIR`).
- **Directional asymmetry:** `A -> B` support is tracked independently from `B -> A`. The swap button checks reverse-direction support before swapping.

## Updating Live Coverage

1. Configure one or more provider credentials in `.env` (see [providers.md](providers.md)).
2. Start the backend API.
3. Call `POST /api/v1/admin/providers/{slug}/sync` (or click **Sync Capabilities** in the Admin Dashboard).
4. Run the real-provider integration checks documented in [testing.md](testing.md).
