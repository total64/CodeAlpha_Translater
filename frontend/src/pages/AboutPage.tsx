import React from "react";
import { useWorkspace } from "../contexts/WorkspaceContext";

export function AboutPage() {
  const { health } = useWorkspace();
  return (
    <div className="flex flex-col gap-8 max-w-4xl">
      <div>
        <p className="kicker mb-2.5">Documentation &amp; Transparency</p>
        <h1 className="font-serif text-2xl sm:text-[28px] font-bold tracking-tight leading-none">
          About &amp; Help
        </h1>
      </div>

      <section className="lux-panel p-7 space-y-4 text-sm lux-muted leading-relaxed">
        <h2 className="font-serif text-2xl lux-text">Four-Mode Global Translation Platform</h2>
        <p>
          AbayaAi Global connects <strong className="lux-text">Text</strong>,{" "}
          <strong className="lux-text">Document</strong>, <strong className="lux-text">Image</strong> and{" "}
          <strong className="lux-text">Audio</strong> translation workflows to one shared, provider-independent
          backend translation engine serving{" "}
          <span className="lux-text tabular-nums">{health?.catalogue_languages ?? "237"}</span>{" "}
          standardized BCP 47 language entries (including LTR and RTL scripts).
        </p>
      </section>

      <section className="lux-panel p-7 space-y-3 text-sm lux-muted leading-relaxed">
        <h2 className="font-serif text-2xl lux-text">Processing Workflows</h2>
        <ul className="space-y-2.5">
          <li> <strong className="lux-text">Text:</strong> Auto-detection, swap, copy, share, TXT export and real neural text-to-speech playback.</li>
          <li> <strong className="lux-text">Document:</strong> PDF, DOCX, and TXT extraction (headings, paragraphs, tables), batched translation via the shared engine, side-by-side preview and downloadable PDF, DOCX and TXT outputs.</li>
          <li> <strong className="lux-text">Image:</strong> Real OCR extraction with region bounding boxes (RapidOCR / Tesseract / Google Vision), shared translation and dual output views (Extracted Translation &amp; Translated Image overlay PNG/JPG).</li>
          <li> <strong className="lux-text">Audio:</strong> File upload or live microphone recording with playback before submit, speech-to-text transcription, shared translation and downloadable neural MP3 speech output.</li>
        </ul>
      </section>

      <section className="lux-panel p-7 space-y-3 text-sm lux-muted leading-relaxed">
        <h2 className="font-serif text-2xl lux-text">Privacy &amp; Limitations</h2>
        <p>
          No user accounts or translation history are stored by default. Temporary uploaded documents, images and
          generated audio files expire and are deleted automatically after 24 hours. Machine translation is
          automated output and should be reviewed by a human for legal, medical or safety-critical use.
        </p>
      </section>

    </div>
  );
}
