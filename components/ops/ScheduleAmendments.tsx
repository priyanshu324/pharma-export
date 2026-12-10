import { DetailList, Panel } from "@/components/account/PortalHeader";
import { ApiForm } from "@/components/admin/ApiForm";
import { StatusPill } from "@/components/rfq/Display";
import { formatDateTime } from "@/lib/portal/labels";
import type { Tone } from "@/lib/rfq/labels";
import { formatMoney } from "@/lib/rfq/money";

type PlanView = { terms: string; advance_amount: string; balance_amount: string; advance_percent: number | null };
export type ScheduleAmendment = {
  id: string;
  status: "requested" | "approving" | "approved" | "rejected" | "cancelled" | "failed";
  proposed: PlanView;
  previous: PlanView;
  reason: string;
  buyer_agreement: string;
  requested_by: string | null;
  requested_by_id: string;
  requested_at: string;
  decided_by: string | null;
  decided_at: string | null;
  decision_note: string | null;
  failure: string | null;
};
export type ScheduleRevision = { terms: string; advance_amount: string; balance_amount: string; source: string | null; set_at: string | null; replaced_at: string | null };
export type AmendmentList = { items: ScheduleAmendment[]; revisions: ScheduleRevision[]; can_request: boolean; can_decide: boolean; me: string };

const LABELS: Record<ScheduleAmendment["status"], string> = {
  requested: "Awaiting approval", approving: "Being applied", approved: "Approved", rejected: "Rejected", cancelled: "Cancelled", failed: "Not applied",
};
const TONE: Record<ScheduleAmendment["status"], Tone> = {
  requested: "action", approving: "info", approved: "success", rejected: "danger", cancelled: "muted", failed: "danger",
};

/** P7: amendments of the order's payment schedule (finance asks, another finance user approves) and earlier schedules. */
export function ScheduleAmendmentsPanel({ orderId, currency, data }: { orderId: string; currency: string; data: AmendmentList }) {
  if (!data.items.length && !data.revisions.length && !data.can_request) return null;
  return (
    <Panel title="Payment schedule changes" id="schedule-amendments"
      description="The schedule changes only when the buyer has agreed in writing and a second finance user approves. Earlier schedules are kept.">
      {data.items.length ? (
        <ul className="space-y-4">
          {data.items.map((a) => (
            <li key={a.id} className="rounded-2xl border border-line p-4">
              <div className="flex flex-wrap items-start justify-between gap-2">
                <p className="text-sm font-semibold text-brand-900">{a.proposed.terms}</p>
                <StatusPill label={LABELS[a.status]} tone={TONE[a.status]} />
              </div>
              <div className="mt-3">
                <DetailList rows={[
                  ["Was", a.previous.terms],
                  ["New advance", formatMoney(a.proposed.advance_amount, currency)],
                  ["Reason", a.reason],
                  ["Buyer agreement", a.buyer_agreement],
                  ["Asked by", `${a.requested_by ?? "Unknown"}, ${formatDateTime(a.requested_at)}`],
                  ...(a.decided_by ? [["Decided by", `${a.decided_by}, ${formatDateTime(a.decided_at)}${a.decision_note ? `: ${a.decision_note}` : ""}`] as [string, string]] : []),
                  ...(a.failure ? [["Not applied", a.failure] as [string, string]] : []),
                ]} />
              </div>
              {a.status === "requested" ? (
                <div className="mt-4 grid gap-4 border-t border-line pt-4">
                  {data.can_decide && a.requested_by_id !== data.me ? (
                    <ApiForm endpoint={`/api/admin/schedule-amendments/${a.id}/decision`} submitLabel="Record decision" success="Decision recorded."
                      confirm="Record this decision? Approving changes the order's payment schedule and tells the buyer."
                      fields={[
                        { name: "decision", label: "Decision", type: "select", wide: true, options: [{ value: "approve", label: "Approve" }, { value: "reject", label: "Reject" }] },
                        { name: "note", label: "Note", type: "textarea", wide: true },
                      ]} />
                  ) : a.requested_by_id === data.me ? (
                    <ApiForm endpoint={`/api/admin/schedule-amendments/${a.id}/cancel`} submitLabel="Cancel request" variant="secondary" success="Request cancelled."
                      fields={[{ name: "reason", label: "Reason", type: "textarea", wide: true }]} />
                  ) : null}
                </div>
              ) : null}
            </li>
          ))}
        </ul>
      ) : null}
      {data.revisions.length ? (
        <div className="mt-4">
          <h3 className="text-sm font-semibold text-brand-900">Earlier schedules</h3>
          <ul className="mt-2 space-y-1 text-sm text-muted">
            {data.revisions.map((r, i) => (
              <li key={`${r.set_at}-${i}`}>{r.terms} (in force {formatDateTime(r.set_at)} to {formatDateTime(r.replaced_at)})</li>
            ))}
          </ul>
        </div>
      ) : null}
      {data.can_request ? (
        <div className="mt-4 border-t border-line pt-4">
          <h3 className="text-sm font-semibold text-brand-900">Ask for a change</h3>
          <ApiForm endpoint={`/api/admin/orders/${orderId}/schedule-amendments`} submitLabel="Ask for approval" success="Sent for approval."
            fields={[
              { name: "plan.policy", label: "Policy", type: "select", wide: true,
                options: [{ value: "standard_70_30", label: "Standard 70/30" }, { value: "custom", label: "Custom split" }] },
              { name: "plan.basis", label: "Custom split by", type: "select", wide: true, defaultValue: "percent",
                options: [{ value: "percent", label: "Percentage" }, { value: "fixed", label: "Fixed advance amount" }], hint: "Ignored for the standard policy." },
              { name: "plan.advance_percent", label: "Advance (%)", type: "int", optional: true, hint: "Custom percentage split only." },
              { name: "plan.advance_amount", label: `Advance (${currency})`, type: "money", optional: true, hint: "Custom fixed split only." },
              { name: "reason", label: "Reason", type: "textarea", wide: true },
              { name: "buyer_agreement", label: "Buyer's written agreement", wide: true, hint: "Where it is recorded, for example an email date or a signed letter reference." },
            ]} />
        </div>
      ) : null}
    </Panel>
  );
}
