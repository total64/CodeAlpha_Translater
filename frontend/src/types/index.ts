export interface LanguageCapabilities {
  text: boolean;
  detect: boolean;
  document: boolean;
  ocr: boolean;
  stt: boolean;
  tts: boolean;
  conversation: boolean;
}

export interface Language {
  id: string;
  code: string;
  iso_639_1?: string | null;
  iso_639_3?: string | null;
  display_name: string;
  native_name: string;
  script: string;
  direction: "ltr" | "rtl";
  region_or_variant?: string | null;
  family?: string | null;
  aliases: string[];
  quality_status: "verified" | "beta" | "unverified";
  quality_notes?: string | null;
  capabilities: LanguageCapabilities;
  providers: string[];
}

export interface TranslateResponse {
  request_id: string;
  status: string;
  source_language: string;
  detected_source_language?: string | null;
  detected_confidence?: number | null;
  target_language: string;
  translation: string;
  provider: string;
  latency_ms: number;
  quality_notice?: string | null;
  machine_generated: boolean;
}

export interface ProcessingJob {
  id: string;
  job_type: string;
  status: "queued" | "processing" | "completed" | "failed" | "cancelled";
  progress: number;
  source_language: string;
  target_language: string;
  detected_source_language?: string | null;
  provider_slug?: string | null;
  formatting_preserved: boolean;
  result_metadata: Record<string, any>;
  error_code?: string | null;
  error_message?: string | null;
  expires_at: string;
  created_at: string;
  updated_at: string;
}

export interface DirectionAvailability {
  source_language: string;
  target_language: string;
  feature: string;
  available: boolean;
  providers: string[];
  reason?: string | null;
}

export interface HealthStatus {
  status: string;
  version: string;
  database: string;
  catalogue_languages: number;
  enabled_providers: string[];
  live_translation_ready: boolean;
  modes?: string[];
}
