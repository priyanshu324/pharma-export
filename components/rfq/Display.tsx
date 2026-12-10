import { Download, FileText } from "lucide-react";

import { rfqDocumentLabels, toneClasses, type Tone } from "@/lib/rfq/labels";
import type { Message, RfqDocument } from "@/lib/rfq/types";
import { formatDateTime } from "@/lib/portal/labels";

export function StatusPill({ label, tone }: { label: string; tone: Tone }) {
  return (
    <span className={`inline-flex items-center gap-1.5 whitespace-nowrap rounded-full px-2.5 py-1 text-xs font-semibold ring-1 ring-inset ${toneClasses[tone]}`}>
      <span className="h-1.5 w-1.5 rounded-full bg-current" aria-hidden="true" />
      {label}
    </span>
  );
}

/** Messages between the buyer and the sales team. Buyers see "Our team"; staff see who wrote each message. */
export function Conversation({ messages, viewer, empty }: { messages: Message[]; viewer: "buyer" | "staff"; empty: string }) {
  if (!messages.length) return <p className="text-sm text-muted">{empty}</p>;
  return (
    <ol className="space-y-3">
      {messages.map((m, i) => {
        const mine = m.side === viewer;
        const who =
          viewer === "buyer"
            ? m.side === "buyer"
              ? "You"
              : "Our team"
            : m.side === "staff"
              ? (m.author ?? "Staff")
              : `Buyer${m.author ? ` · ${m.author}` : ""}`;
        return (
          <li key={`${m.at}-${i}`} className={`flex ${mine ? "justify-end" : "justify-start"}`}>
            <div className={`max-w-[90%] rounded-2xl px-4 py-3 text-sm sm:max-w-[80%] ${mine ? "bg-brand-800 text-white" : "border border-line bg-surface text-ink"}`}>
              <p className={`text-xs font-semibold ${mine ? "text-white/80" : "text-muted"}`}>
                {who} · {formatDateTime(m.at)}
              </p>
              <p className="mt-1 whitespace-pre-line break-words">{m.body}</p>
            </div>
          </li>
        );
      })}
    </ol>
  );
}

export function DocumentList({ documents, hrefBase, labels = rfqDocumentLabels }: { documents: RfqDocument[]; hrefBase: string; labels?: Record<string, string> }) {
  if (!documents.length) return <p className="text-sm text-muted">No documents attached.</p>;
  return (
    <ul className="divide-y divide-line rounded-2xl border border-line">
      {documents.map((doc) => (
        <li key={doc.id} className="flex items-center justify-between gap-3 p-3.5 text-sm">
          <span className="flex min-w-0 items-center gap-3">
            <FileText className="h-5 w-5 shrink-0 text-brand-800" aria-hidden="true" />
            <span className="min-w-0">
              <span className="block truncate font-semibold text-ink">{doc.filename}</span>
              <span className="block text-xs text-muted">
                {labels[doc.document_type] ?? doc.document_type} · {formatDateTime(doc.uploaded_at)}
              </span>
            </span>
          </span>
          <a href={`${hrefBase}/${doc.id}`} className="inline-flex shrink-0 items-center gap-1.5 rounded-lg px-2.5 py-1.5 font-semibold text-brand-800 hover:bg-mist">
            <Download className="h-4 w-4" aria-hidden="true" />
            Download<span className="sr-only"> {doc.filename}</span>
          </a>
        </li>
      ))}
    </ul>
  );
}

export function Timeline({ entries }: { entries: { label: string; at: string; note?: string | null; actor?: string | null }[] }) {
  if (!entries.length) return <p className="text-sm text-muted">No activity yet.</p>;
  return (
    <ol className="relative space-y-4 border-l border-line pl-5 text-sm">
      {entries.map((e, i) => (
        <li key={`${e.at}-${i}`} className="relative">
          <span className="absolute -left-[1.6rem] top-1.5 h-2.5 w-2.5 rounded-full border-2 border-white bg-accent-500 ring-1 ring-line" aria-hidden="true" />
          <p className="font-semibold text-ink">{e.label}</p>
          <p className="text-xs text-muted">
            {formatDateTime(e.at)}
            {e.actor ? ` · ${e.actor}` : ""}
          </p>
          {e.note ? <p className="mt-1 whitespace-pre-line break-words text-ink">{e.note}</p> : null}
        </li>
      ))}
    </ol>
  );
}
