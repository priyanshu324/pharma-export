import { Panel } from "@/components/account/PortalHeader";
import { ApiForm } from "@/components/admin/ApiForm";
import { StatusPill } from "@/components/rfq/Display";
import { formatDate, formatDateTime } from "@/lib/portal/labels";
import type { Tone } from "@/lib/rfq/labels";

type Details = { batch_number?: string; manufacturing_date?: string; expiry_date?: string };
export type BatchCorrection = {
  id: string;
  batch_id: string;
  status: "requested" | "approving" | "approved" | "rejected" | "cancelled" | "failed";
  before: Details;
  after: Details;
  reason: string;
  requested_by: string | null;
  requested_by_id: string;
  requested_at: string;
  decided_by: string | null;
  decided_at: string | null;
  decision_note: string | null;
  failure: string | null;
};
export type BatchCorrectionList = { items: BatchCorrection[]; me: string; can_request: boolean; can_decide: boolean };

const LABELS: Record<BatchCorrection["status"], string> = {
  requested: "Awaiting approval", approving: "Being applied", approved: "Applied", rejected: "Rejected", cancelled: "Cancelled", failed: "Not applied",
};
const TONE: Record<BatchCorrection["status"], Tone> = {
  requested: "action", approving: "info", approved: "success", rejected: "danger", cancelled: "muted", failed: "danger",
};
const FIELD_LABELS: Record<keyof Details, string> = { batch_number: "Batch number", manufacturing_date: "Manufactured", expiry_date: "Expiry" };

function show(field: keyof Details, value: string | undefined) {
  if (!value) return "—";
  return field === "batch_number" ? value : formatDate(value);
}

/**
 * P7: controlled correction of a batch's number or dates. Inventory asks with a reason, a quality user who is not the
 * requester approves; only while the batch is in quarantine, unreserved and never on an order or shipment.
 */
export function BatchCorrectionsPanel({ batchId, eligible, data }: { batchId: string; eligible: boolean; data: BatchCorrectionList }) {
  const open = data.items.find((c) => c.status === "requested");
  if (!data.items.length && !(data.can_request && eligible)) return null;
  return (
    <Panel title="Detail corrections" id="corrections"
      description="A typo in the batch number or dates is corrected only with a reason and a second person's approval, and only before the batch is released, reserved or used on any paperwork. Quantities are never corrected here.">
      {data.items.length ? (
        <ul className="space-y-4">
          {data.items.map((c) => (
            <li key={c.id} className="rounded-2xl border border-line p-4 text-sm">
              <div className="flex flex-wrap items-start justify-between gap-2">
                <ul className="space-y-1">
                  {(Object.keys(c.after) as (keyof Details)[]).map((f) => (
                    <li key={f}><span className="font-semibold">{FIELD_LABELS[f]}:</span> {show(f, c.before[f])} → <strong>{show(f, c.after[f])}</strong></li>
                  ))}
                </ul>
                <StatusPill label={LABELS[c.status]} tone={TONE[c.status]} />
              </div>
              <p className="mt-2 whitespace-pre-line break-words">{c.reason}</p>
              <p className="mt-1 text-xs text-muted">
                Asked by {c.requested_by ?? "a former staff member"} on {formatDateTime(c.requested_at)}
                {c.decided_by ? ` · decided by ${c.decided_by} on ${formatDateTime(c.decided_at)}` : ""}
              </p>
              {c.decision_note ? <p className="mt-1 text-xs">Decision note: {c.decision_note}</p> : null}
              {c.failure ? <p className="mt-1 text-xs text-red-700">{c.failure}</p> : null}
              {c.status === "requested" && data.can_decide && c.requested_by_id !== data.me ? (
                <div className="mt-4 border-t border-line pt-4">
                  <ApiForm endpoint={`/api/admin/batch-corrections/${c.id}/decision`} submitLabel="Record decision" variant="secondary"
                    success="Decision recorded." confirm="Record this decision? An approval rewrites the batch details at once."
                    fields={[{ name: "decision", label: "Decision", type: "select", options: [{ value: "approve", label: "Approve" }, { value: "reject", label: "Reject" }] },
                      { name: "note", label: "Note", type: "textarea", wide: true }]} />
                </div>
              ) : null}
              {c.status === "requested" && c.requested_by_id === data.me ? (
                <div className="mt-4 border-t border-line pt-4">
                  <p className="mb-2 text-xs text-muted">Another quality user has to decide this request.</p>
                  <ApiForm endpoint={`/api/admin/batch-corrections/${c.id}/cancel`} submitLabel="Cancel request" variant="secondary"
                    success="Request cancelled." fields={[{ name: "reason", label: "Why cancel", type: "textarea", wide: true }]} />
                </div>
              ) : null}
            </li>
          ))}
        </ul>
      ) : null}
      {data.can_request && eligible && !open ? (
        <div className={data.items.length ? "mt-6 border-t border-line pt-5" : ""}>
          <ApiForm endpoint={`/api/admin/batches/${batchId}/corrections`} submitLabel="Ask for a correction" variant="secondary"
            success="Correction requested. A quality user has been asked to approve it."
            fields={[
              { name: "batch_number", label: "Correct batch number", optional: true },
              { name: "manufacturing_date", label: "Correct manufacturing date", type: "date", optional: true },
              { name: "expiry_date", label: "Correct expiry date", type: "date", optional: true },
              { name: "reason", label: "Reason, with the evidence (CoA, label)", type: "textarea", wide: true },
            ]} />
        </div>
      ) : null}
    </Panel>
  );
}
