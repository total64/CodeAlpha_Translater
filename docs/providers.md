# Translation Provider Evaluation

Last updated: 2026-12-21

This document evaluates translation, OCR, and speech providers against our global coverage goal (**190+ languages in the catalogue**), capability accuracy, privacy, pricing, and portability.

> **Important honesty rule:** No single provider is assumed to cover all 190+ languages or every modality. Every language, direction, and modality exposed to end users is gated by the live **capability matrix** in the database and only activated when a configured adapter passes health/capability verification.

## Provider Comparison Matrix

| Provider | Text Languages (documented) | Auto-Detect | Document Translation | Glossaries | Speech / OCR | Data Retention / Privacy | API / Deployment |
|---|---|---|---|---|---|---|---|
| **Google Cloud Translation API** | Dynamic official `supportedLanguages` catalogue (includes Oromo, `om`; listed-language pairs are supported) | Yes | Extracted text/documents | Yes | Separate Cloud Speech-to-Text, Text-to-Speech & Vision OCR APIs | Google Cloud DPA; customer content not used to train foundation models | REST: Basic v2 API key or Advanced v3 service account |
| **Microsoft Azure AI Translator** | **100+ languages & dialects** (dynamic `/languages` endpoint) | Yes | Yes (PDF, DOCX, PPTX, XLSX, HTML, TXT) | Yes (Dynamic Dictionary / Custom Translator) | Separate Azure AI Speech & Azure AI Vision OCR | Enterprise DPA; zero data retention option for eligible tiers | REST with key + region |
| **DeepL API** | **100+ languages** (expanded significantly from ~36) | Yes | Yes (DOCX, PPTX, XLSX, PDF, TXT, HTML) | Yes (for supported pairs) | Text & documents focus | DeepL Pro does not retain/train on user text; Free tier differs | REST with auth key |
| **Amazon Translate** | **75 languages & variants** | Yes (via Comprehend / auto) | Yes (batch S3 jobs: TXT, HTML, DOCX) | Yes (Custom Terminology) | Separate AWS Transcribe, Polly, Textract | AWS DPA; opt-out of content improvement | IAM / AWS SDK / SigV4 |
| **LibreTranslate (Self-Hosted)** | ~30–50+ (Argos Translate models; varies by image) | Yes | Optional file endpoint | No native glossary API | Text focus | 100% self-hosted; zero third-party egress | Open-source REST (AGPL-3.0) |
| **MyMemory (Public REST)** | Broad community/MT pairs (varies) | Limited | No | No | Text only | Public/free tier logs/contributes unless paid/private key | Free low-quota REST (testing only) |

## Routing & Selection Strategy

1. **Primary provider selection:** Configure `GOOGLE_CLOUD_TRANSLATE_ENABLED=true` and at least one official provider credential. Provider language lists and observed pair outcomes populate the capability registry; do not infer support for every catalogue language.
2. **Multi-provider union:** To exceed 190+ catalogue entries and fill directional or modality gaps, the backend combines verified capability records across all enabled adapters (e.g., Google Cloud + Azure + DeepL + Amazon + LibreTranslate).
3. **Direction-aware fallback:** `ProviderRouter` checks enabled adapters against the provider capability registry, skips pairs previously rejected as unsupported, and temporarily opens a circuit after rate limits, timeouts, or outages before trying the next eligible provider.
4. **Honest degradation when unconfigured:** When zero live translation providers have credentials configured, the API **never fabricates translations**. It returns a normalized `503 PROVIDER_NOT_CONFIGURED` error detailing which providers can be enabled and how to configure them, while keeping the catalogue, auth, history, glossaries, admin panel, and document extraction inspection usable.
5. **Detection fallback:** If configured language-detection providers are unavailable or rate-limited, the backend uses a dependency-free local detector for common languages and scripts. It reports `local` as the provider; ambiguous text still returns an explicit error rather than an unverified guess.
6. **MyMemory fallback:** MyMemory is a public testing fallback. `MYMEMORY_MACHINE_TRANSLATION_ENABLED=true` allows results that the provider explicitly identifies as machine-generated when no reliable human-reviewed match is available. These results are labeled in the response and should be checked; translation quality and language-pair coverage are not guaranteed. MyMemory rejects some catalogue codes, including Gaa (`gaa`) and Krio (`kri`); enabling machine translation does not add provider coverage. Known unreliable English → Afaan Oromo translation-memory matches remain rejected, but explicitly identified machine-generated fallback results may be returned. Do not send sensitive content to this public API.

## Credential Setup Links

- **Google Cloud Translation API:** Create a GCP project and enable the *Cloud Translation API*. Use `GOOGLE_TRANSLATE_API_KEY` for Basic v2, or supply `GOOGLE_CLOUD_PROJECT_ID` + `GOOGLE_APPLICATION_CREDENTIALS` for Advanced v3.
- **Azure AI Translator:** Create a Translator resource in Azure Portal; set `AZURE_TRANSLATOR_KEY`, `AZURE_TRANSLATOR_REGION`, and `AZURE_TRANSLATOR_ENDPOINT`.
- **DeepL API:** Create a DeepL API key (`api-free.deepl.com` or `api.deepl.com`); set `DEEPL_API_KEY` and `DEEPL_API_URL`.
- **Amazon Translate:** Create an IAM user/role with `translate:TranslateText`; set `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, and `AWS_REGION`.
- **LibreTranslate (Self-hosted):** Run `docker run -ti --rm -p 5000:5000 libretranslate/libretranslate`; set `LIBRETRANSLATE_ENABLED=true` and `LIBRETRANSLATE_URL=http://localhost:5000`.
- **Local OCR (Tesseract):** Install Tesseract OCR on the host/container and optional language packs; `OCR_PROVIDER=tesseract` or `auto` uses `pytesseract` when installed.

### Text-to-speech

Edge Neural TTS remains the first choice when it has a compatible native voice. Azure Speech and Google Cloud TTS are used as language-compatible fallbacks when their backend credentials are configured; synthesis only selects voices whose advertised locale matches the requested language. Provider keys are read from backend settings and are never sent to the frontend.

- **Azure Speech:** Set `AZURE_SPEECH_KEY` and `AZURE_SPEECH_REGION`.
- **Google Cloud TTS:** Enable the Cloud Text-to-Speech API and set `GOOGLE_SPEECH_API_KEY`.

The `/api/v1/speech/tts-support` endpoint reports the provider and voice available for a language. Unsupported languages remain unavailable rather than receiving an unrelated voice.
