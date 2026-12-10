import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { Suspense } from "react";

import { DetailList, Panel } from "@/components/account/PortalHeader";
import { ApiForm } from "@/components/admin/ApiForm";
import { AdminFrame } from "@/components/admin/Kit";
import { PageSkeleton } from "@/components/layout/PageSkeleton";
import { PaymentSummaryPanel } from "@/components/ops/OrderParts";
import { DocumentList, StatusPill, Timeline } from "@/components/rfq/Display";
import { Notice } from "@/components/ui/Notice";
import { can } from "@/lib/auth/capabilities";
import { authRoutes } from "@/lib/auth/options";
import { BackendError, backendGet, requireUser } from "@/lib/auth/server";
import { orderStatusLabels, paymentMethodLabels, paymentStatusLabels, paymentTone } from "@/lib/ops/labels";
import { VOID_REASON_BUYER_NOTICE, voidConfirmText } from "@/lib/ops/notices";
import type { Payment } from "@/lib/ops/types";
import { formatDate, formatDateTime } from "@/lib/portal/labels";
import { formatMoney } from "@/lib/rfq/money";

export const metadata: Metadata = { title: "Payment", robots: { index: false, follow: false } };
export const instant = false;

const AUDIT_LABELS: Record<string, string> = {
  "payment.recorded": "Payment recorded",
  "payment.verified": "Verified against the bank",
  "payment.rejected": "Marked as not confirmed",
  "payment.voided": "Voided",
  "payment.verify_refused": "Verification refused",
  "payment.reject_refused": "Rejection refused: recorded by the same person",
  "payment.document_downloaded": "Document downloaded",
  "payment.refund_requested": "Refund requested",
  "payment.refund_approved": "Refund approved",
  "payment.refund_rejected": "Refund rejected",
  "payment.refund_cancelled": "Refund cancelled",
  "payment.refund_paid": "Refund paid out",
  "payment.refund_refused": "Refund refused: above the refundable amount",
};

const REFUND_LABELS: Record<string, string> = {
  requested: "Refund requested", approved: "Refund approved", rejected: "Refund rejected", cancelled: "Refund cancelled", paid: "Refund paid out",
};
const REFUND_TONE = { requested: "action", approved: "info", rejected: "danger", cancelled: "muted", paid: "success" } as const;

const POSITION_TEXT: Record<string, string> = {
  verified: "Counts towards the order as follows (verified payments pay the advance first, in the order they were verified):",
  if_verified: "Not counted yet. Once verified, it would count towards the order as follows:",
  not_counted: "Counts towards nothing: only verified payments count.",
};

export default function AdminPaymentPage({ params }: PageProps<"/admin/payments/[id]">) {
  return (
    <Suspense fallback={<PageSkeleton label="Loading the payment…" />}>
      <PaymentView params={params} />
    </Suspense>
  );
}

async function PaymentView({ params }: { params: PageProps<"/admin/payments/[id]">["params"] }) {
  const { id } = await params;
  const me = await requireUser({ next: `${authRoutes.adminPayments}/${id}`, staff: true, module: "payments" });
  let p: Payment;
  try {
    const data = await backendGet<{ payment: Payment }>(`/api/admin/payments/${encodeURIComponent(id)}`);
    if (!data) notFound();
    p = data.payment;
  } catch (error) {
    if (error instanceof BackendError && (error.status === 404 || error.status === 422)) notFound();
    throw error;
  }
  const pos = p.schedule_position;
  const sched = p.order_payments?.schedule;
  const pending = p.status === "pending_verification";
  const canManageRefunds = can(me, "payments", "manage");
  return (
    <AdminFrame me={me} section="payments" eyebrow="Payment" title={`${p.reference} · ${formatMoney(p.amount, p.currency)}`}
      header={
        <div className="mt-4 flex flex-wrap items-center gap-3 text-sm">
          <StatusPill label={paymentStatusLabels[p.status] ?? p.status} tone={paymentTone(p.status)} />
          <Link href={`${authRoutes.adminOrders}/${p.order.id}`} className="font-semibold text-brand-800 hover:underline">{p.order.reference}</Link>
          {p.buyer ? <span className="text-muted">{p.buyer}</span> : null}
        </div>
      }>
      <div className="grid gap-6 lg:grid-cols-12">
        <div className="min-w-0 space-y-6 lg:col-span-8">
          <Panel title="Payment" id="payment">
            <DetailList rows={[
              ["Reference", p.reference],
              ["Order", <Link key="o" href={`${authRoutes.adminOrders}/${p.order.id}`} className="text-brand-800 hover:underline">{p.order.reference}</Link>],
              ["Buyer", p.buyer ?? "—"],
              ["Amount", `${formatMoney(p.amount, p.currency)} ${p.currency}`],
              ["Method", paymentMethodLabels[p.method] ?? p.method],
              ["Transaction reference", p.transaction_reference],
              ["Payment date", formatDate(p.payment_date)],
              ["Reported by", p.source === "buyer" ? `The buyer${p.recorded_by ? ` (${p.recorded_by})` : ""}` : (p.recorded_by ?? "Staff")],
              ["Recorded", formatDateTime(p.created_at)],
              ["Last changed", p.updated_at ? formatDateTime(p.updated_at) : "—"],
              ["Note", p.note ?? "—"],
            ]} />
          </Panel>

          {p.verification || p.rejection_reason || p.void_reason ? (
            <Panel title="Decision" id="decision">
              {p.verification ? (
                <DetailList rows={[
                  ["Verified by", p.verification.by ?? "—"], ["Verified on", formatDateTime(p.verified_at)],
                  ["Bank reference", p.verification.bank_reference], ["Received on", formatDate(p.received_on)], ["Note", p.verification.note ?? "—"],
                ]} />
              ) : null}
              {p.rejection_reason ? (
                <DetailList rows={[["Not confirmed by", p.rejected_by ?? "—"], ["On", formatDateTime(p.rejected_at)], ["Reason", p.rejection_reason]]} />
              ) : null}
              {p.void_reason ? (
                <DetailList rows={[["Voided by", p.voided_by ?? "—"], ["On", formatDateTime(p.voided_at)], ["Reason", p.void_reason]]} />
              ) : null}
            </Panel>
          ) : null}

          {p.can_verify || p.can_void || p.void_blocked || p.review_blocked ? (
            <Panel title="Actions" id="actions" description="Only a payment awaiting verification can change. Verified, not confirmed and voided payments are final.">
              <div className="grid gap-6 lg:grid-cols-2">
                {p.duplicate_warnings?.length ? (
                  <Notice tone="caution" title="Same transaction reference on other payments" className="lg:col-span-2">
                    Check the bank statement: these payments quote the same reference. One bank transfer can verify only one payment.
                    <ul className="mt-2 list-disc space-y-1 pl-5">
                      {p.duplicate_warnings.map((w) => (
                        <li key={w.payment_id}><Link href={`${authRoutes.adminPayments}/${w.payment_id}`} className="font-semibold underline">{w.payment}</Link> · {w.transaction_reference} · {w.same_order ? "this order" : (w.order ?? "another order")} · {w.status.replaceAll("_", " ")}</li>
                      ))}
                    </ul>
                  </Notice>
                ) : null}
                {p.can_verify ? (
                  <ApiForm endpoint={`/api/admin/payments/${p.id}/verify`} submitLabel="Verify against bank" success="Payment verified."
                    fields={[{ name: "bank_reference", label: "Bank statement or credit reference" }, { name: "received_on", label: "Received on", type: "date" },
                      { name: "note", label: "Note", type: "textarea", optional: true, wide: true }]} />
                ) : p.review_blocked ? <p role="note" className="rounded-2xl border border-amber-300/70 bg-amber-50 p-4 text-sm text-amber-950">{p.review_blocked}</p> : null}
                {p.can_void ? (
                  <ApiForm endpoint={`/api/admin/payments/${p.id}/void`} variant="danger" submitLabel="Void payment" success="Payment voided."
                    confirm={voidConfirmText(p.reference)}
                    fields={[{ name: "reason", label: "Reason for voiding (at least 10 characters, shared with the buyer)", type: "textarea", wide: true,
                      hint: `${VOID_REASON_BUYER_NOTICE} For example: recorded twice, wrong order, or the buyer withdrew the report.` }]} />
                ) : p.void_blocked ? <p className="text-sm text-muted">{p.void_blocked}</p> : null}
              </div>
            </Panel>
          ) : null}

          {p.status === "verified" && (p.refunds?.length || p.can_refund) ? (
            <Panel title="Refunds" id="refunds"
              description={`Refunded so far: ${formatMoney(p.refunded ?? "0", p.currency)} ${p.currency}. Still refundable: ${formatMoney(p.refund_eligible ?? "0", p.currency)} ${p.currency}. A refund is requested by one finance user and approved and paid out by another; the payment itself is never changed.`}>
              <div className="space-y-6">
                {(p.refunds ?? []).map((r) => {
                  const own = r.requested_by_id === me.user.id;
                  return (
                    <div key={r.id} className="rounded-2xl border border-line p-4">
                      <div className="flex flex-wrap items-center gap-3 text-sm">
                        <span className="font-semibold">{r.reference}</span>
                        <StatusPill label={REFUND_LABELS[r.status] ?? r.status} tone={REFUND_TONE[r.status]} />
                        <span>{formatMoney(r.amount, r.currency)} {r.currency}</span>
                      </div>
                      <DetailList rows={[
                        ["Reason", r.reason], ["Requested by", `${r.requested_by ?? "—"} · ${formatDateTime(r.requested_at)}`],
                        ["Decision", r.decided_by ? `${r.decided_by} · ${formatDateTime(r.decided_at)}${r.decision_note ? ` · ${r.decision_note}` : ""}` : "—"],
                        ["Paid out", r.paid ? `${formatDate(r.paid.paid_on)} · bank reference ${r.paid.bank_reference}${r.paid.by ? ` · recorded by ${r.paid.by}` : ""}` : "—"],
                      ]} />
                      {canManageRefunds && r.status === "requested" && !own ? (
                        <ApiForm endpoint={`/api/admin/refunds/${r.id}/decision`} submitLabel="Record decision" success="Decision recorded."
                          fields={[{ name: "decision", label: "Decision", type: "select", options: [{ value: "approve", label: "Approve" }, { value: "reject", label: "Reject" }] },
                            { name: "note", label: "Note (at least 5 characters)", type: "textarea", wide: true }]} />
                      ) : null}
                      {canManageRefunds && r.status === "requested" ? (
                        <ApiForm endpoint={`/api/admin/refunds/${r.id}/cancel`} variant="danger" submitLabel="Cancel refund request" success="Refund request cancelled."
                          fields={[{ name: "reason", label: "Reason (at least 10 characters)", type: "textarea", wide: true }]} />
                      ) : null}
                      {canManageRefunds && r.status === "approved" && !own ? (
                        <ApiForm endpoint={`/api/admin/refunds/${r.id}/paid`} submitLabel="Record refund as paid" success="Refund recorded as paid."
                          fields={[{ name: "bank_reference", label: "Bank reference of the outgoing transfer" }, { name: "paid_on", label: "Paid on", type: "date" },
                            { name: "note", label: "Note", type: "textarea", optional: true, wide: true }]} />
                      ) : null}
                      {canManageRefunds && own && (r.status === "requested" || r.status === "approved") ? (
                        <p className="mt-3 text-sm text-muted">You requested this refund, so another finance user has to {r.status === "requested" ? "decide on it" : "record it as paid"}.</p>
                      ) : null}
                    </div>
                  );
                })}
                {p.can_refund ? (
                  <ApiForm endpoint={`/api/admin/payments/${p.id}/refunds`} submitLabel="Request refund" success="Refund requested."
                    fields={[{ name: "amount", type: "money", label: `Amount (${p.currency}, at most ${formatMoney(p.refund_eligible ?? "0", p.currency)})` },
                      { name: "reason", label: "Reason (at least 10 characters)", type: "textarea", wide: true }]} />
                ) : null}
              </div>
            </Panel>
          ) : null}

          <Panel title="History" id="history">
            <Timeline entries={(p.history ?? []).map((h) => ({
              label: h.refund_status ? (REFUND_LABELS[h.refund_status] ?? h.refund_status) : (paymentStatusLabels[h.status] ?? h.status),
              at: h.at, note: h.note, actor: h.actor }))} />
          </Panel>

          {p.documents.length ? (
            <Panel title="Documents" id="documents">
              <DocumentList documents={p.documents} hrefBase={`/api/admin/payments/${p.id}/documents`} />
            </Panel>
          ) : null}

          {p.audit ? (
            <Panel title="Audit history" id="audit">
              <Timeline entries={p.audit.map((a) => ({ label: AUDIT_LABELS[a.action] ?? a.action, at: a.at, actor: a.actor, note: a.reason }))} />
            </Panel>
          ) : null}
        </div>

        <aside className="space-y-6 lg:col-span-4">
          {p.order_payments ? (
            <Panel title={`Order ${p.order.reference ?? ""} payments`} id="order-payments"
              description={p.order.status ? `Order status: ${orderStatusLabels[p.order.status] ?? p.order.status}` : undefined}>
              <PaymentSummaryPanel summary={p.order_payments} currency={p.currency} />
            </Panel>
          ) : null}
          {pos && sched ? (
            <Panel title="Against the payment schedule" id="schedule">
              <p className="text-sm text-muted">{POSITION_TEXT[pos.basis]}</p>
              {pos.basis !== "not_counted" ? (
                <DetailList rows={[
                  [sched.advance_percent === null ? "Advance (fixed amount)" : `Advance (${sched.advance_percent}%)`, formatMoney(pos.advance_portion, p.currency)],
                  [sched.balance_percent === null ? "Balance (remainder)" : `Balance (${sched.balance_percent}%)`, formatMoney(pos.balance_portion, p.currency)],
                ]} />
              ) : null}
              {pending ? <Notice tone="caution" className="mt-4">A payment awaiting verification never counts towards dispatch.</Notice> : null}
            </Panel>
          ) : null}
        </aside>
      </div>
    </AdminFrame>
  );
}
