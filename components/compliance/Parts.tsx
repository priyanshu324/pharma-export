import Link from "next/link";

import { SimpleTable } from "@/components/admin/Kit";
import { StatusPill } from "@/components/rfq/Display";
import { Notice } from "@/components/ui/Notice";
import { authRoutes } from "@/lib/auth/options";
import { actionLabel, docTypeLabel, documentStateLabels, documentStateTone, ownerLabels, type ControlledDocument, type HistoryEntry } from "@/lib/compliance/labels";
import { formatDate, formatDateTime } from "@/lib/portal/labels";

/** Why an action is blocked, exactly as the backend reports it. */
export function ComplianceBlocks({ reasons, action }: { reasons?: string[]; action: string }) {
  if (!reasons?.length) return null;
  return (
    <Notice tone="caution" title={`${action} is blocked until these compliance checks are complete`}>
      <ul className="mt-2 list-disc space-y-1 pl-5">
        {reasons.map((r) => <li key={r}>{r}</li>)}
      </ul>
      <p className="mt-3">
        <Link href={authRoutes.adminEligibility} className="font-semibold underline underline-offset-2">Open the eligibility matrix</Link>
      </p>
    </Notice>
  );
}

function show(value: unknown): string {
  if (value === null || value === undefined || value === "") return "—";
  if (Array.isArray(value)) return value.length ? `${value.length} item${value.length === 1 ? "" : "s"}` : "none";
  if (typeof value === "object") return "updated";
  return String(value);
}

/** Audit entries: who, what, when, the reason, and the fields that changed (before → after). */
export function AuditHistory({ entries, empty = "No changes recorded yet." }: { entries: HistoryEntry[]; empty?: string }) {
  if (!entries.length) return <p className="text-sm text-muted">{empty}</p>;
  return (
    <ol className="relative space-y-4 border-l border-line pl-5 text-sm">
      {entries.map((e, i) => (
        <li key={`${e.at}-${i}`} className="relative">
          <span className="absolute -left-[1.6rem] top-1.5 h-2.5 w-2.5 rounded-full border-2 border-white bg-accent-500 ring-1 ring-line" aria-hidden="true" />
          <p className="font-semibold text-ink">{actionLabel(e.action)}{e.version ? <span className="font-normal text-muted"> · version {e.version}</span> : null}</p>
          <p className="text-xs text-muted">{formatDateTime(e.at)} · {e.actor ?? "System"}</p>
          {e.reason ? <p className="mt-1 whitespace-pre-line break-words text-ink">{e.reason}</p> : null}
          {e.before && e.after && e.changed.length ? (
            <ul className="mt-1 space-y-0.5 text-xs text-muted">
              {e.changed.slice(0, 8).map((k) => (
                <li key={k} className="break-words"><span className="font-semibold text-ink">{k.replace(/_/g, " ")}</span>: {show(e.before?.[k])} → {show(e.after?.[k])}</li>
              ))}
            </ul>
          ) : null}
        </li>
      ))}
    </ol>
  );
}

export function DocState({ state }: { state: string }) {
  return <StatusPill label={documentStateLabels[state] ?? state} tone={documentStateTone(state)} />;
}

export function expiryText(d: { expiry_date: string | null; expired: boolean; days_to_expiry: number | null }) {
  if (!d.expiry_date) return "No expiry";
  if (d.expired) return `Expired ${formatDate(d.expiry_date)}`;
  return `${formatDate(d.expiry_date)}${d.days_to_expiry !== null && d.days_to_expiry <= 60 ? ` (${d.days_to_expiry} days)` : ""}`;
}

/** Controlled documents for staff. Files open only through the permission-checked, logged download route. */
export function DocumentTable({ rows, empty, owner = true }: { rows: ControlledDocument[]; empty: string; owner?: boolean }) {
  return (
    <SimpleTable rows={rows} minWidth={owner ? 820 : 640} caption="Controlled documents" empty={empty}
      columns={[
        { header: "Document", cell: (d) => (
          <>
            <Link href={`${authRoutes.adminDocuments}/${d.id}`} className="font-semibold text-brand-800 underline-offset-2 hover:underline">{d.title}</Link>
            <span className="block text-xs text-muted">{docTypeLabel(d.document_type)} · v{d.version}{d.reference_number ? ` · ${d.reference_number}` : ""}</span>
          </>
        ) },
        ...(owner ? [{ header: "Belongs to", cell: (d: ControlledDocument) => <>{d.owner.label ?? "—"}<span className="block text-xs text-muted">{ownerLabels[d.owner.type]}</span></> }] : []),
        { header: "Expiry", cell: (d) => <span className={d.expired ? "font-semibold text-red-800" : ""}>{expiryText(d)}</span> },
        { header: "State", cell: (d) => <DocState state={d.status === "active" ? d.state : d.status} /> },
        { header: "Uploaded", cell: (d) => <>{formatDate(d.uploaded_at)}<span className="block text-xs text-muted">{d.uploaded_by ?? ""}</span></> },
      ]} />
  );
}
