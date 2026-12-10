import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { Suspense } from "react";

import { DetailList, Panel } from "@/components/account/PortalHeader";
import { ApiForm } from "@/components/admin/ApiForm";
import { AdminFrame, SimpleTable } from "@/components/admin/Kit";
import { ComplianceBlocks } from "@/components/compliance/Parts";
import { PageSkeleton } from "@/components/layout/PageSkeleton";
import { ApprovalProgress, OrderLines, OrderTerms, PaymentSummaryPanel } from "@/components/ops/OrderParts";
import { type AmendmentList, ScheduleAmendmentsPanel } from "@/components/ops/ScheduleAmendments";
import { StatusPill, Timeline } from "@/components/rfq/Display";
import { Notice } from "@/components/ui/Notice";
import { authRoutes } from "@/lib/auth/options";
import { BackendError, backendGet, requireUser } from "@/lib/auth/server";
import { approvalSteps, opts, orderStatusLabels, orderTone, paymentMethodLabels, paymentStatusLabels, paymentTone, shipmentStatusLabels, shippingMethodLabels } from "@/lib/ops/labels";
import type { Order } from "@/lib/ops/types";
import { formatDate, formatDateTime } from "@/lib/portal/labels";
import { formatMoney } from "@/lib/rfq/money";

export const metadata: Metadata = { title: "Order", robots: { index: false, follow: false } };
export const instant = false;

type Plan = { lines: { line_index: number; product: { name: string; strength: string }; quantity: number; unit: string; shortfall: number;
  allocations: { batch_number: string; expiry_date: string; location_code: string; quantity: number }[] }[] };

export default function AdminOrderPage({ params }: PageProps<"/admin/orders/[id]">) {
  return (
    <Suspense fallback={<PageSkeleton label="Loading the order…" />}>
      <OrderView params={params} />
    </Suspense>
  );
}

async function OrderView({ params }: { params: PageProps<"/admin/orders/[id]">["params"] }) {
  const { id } = await params;
  const me = await requireUser({ next: `${authRoutes.adminOrders}/${id}`, staff: true, module: "orders" });
  let o: Order;
  try {
    const data = await backendGet<{ order: Order }>(`/api/admin/orders/${encodeURIComponent(id)}`);
    if (!data) notFound();
    o = data.order;
  } catch (error) {
    if (error instanceof BackendError && error.status === 404) notFound();
    throw error;
  }
  const actions = o.allowed_actions ?? [];
  const review = actions.find((a) => a.startsWith("review:"))?.split(":")[1];
  const plan = review === "inventory" ? await backendGet<Plan>(`/api/admin/orders/${o.id}/allocation-plan`) : null;
  const stepLabel = approvalSteps.find((s) => s.key === review)?.label;
  const amendments = await backendGet<AmendmentList>(`/api/admin/orders/${o.id}/schedule-amendments`);

  return (
    <AdminFrame
      me={me}
      section="orders"
      eyebrow="Sales order"
      title={o.reference}
      header={<div className="mt-4 flex flex-wrap items-center gap-3 text-sm"><StatusPill label={orderStatusLabels[o.status] ?? o.status} tone={orderTone(o.status)} /><span className="text-muted">{o.buyer.legal_name} · {formatMoney(o.total, o.currency)}</span></div>}
    >
      <div className="grid gap-6 lg:grid-cols-12">
        <div className="min-w-0 space-y-6 lg:col-span-8">
          <ComplianceBlocks reasons={o.compliance_blocks} action={o.status === "approved" || o.status === "in_fulfilment" ? "Dispatch" : "The compliance and final approvals"} />
          {review && stepLabel ? (
            <Panel title={stepLabel} id="review" description={o.you_approved_a_step ? undefined : "You can give this approval for your role."}>
              {o.you_approved_a_step ? (
                <Notice tone="caution">You already approved another step of this order, so a different person must give this one.</Notice>
              ) : review === "inventory" ? (
                <>
                  {plan?.lines.map((l) => (
                    <div key={l.line_index} className="mb-4 rounded-2xl border border-line p-4 text-sm">
                      <p className="font-semibold text-ink">{l.product.name} {l.product.strength} · {l.quantity} {l.unit}</p>
                      <ul className="mt-1 text-muted">
                        {l.allocations.map((a) => <li key={`${a.batch_number}-${a.location_code}`}>{a.batch_number} (expires {formatDate(a.expiry_date)}) · {a.location_code} · {a.quantity}</li>)}
                      </ul>
                      {l.shortfall ? <p className="mt-1 font-semibold text-red-800">{l.shortfall} {l.unit} short</p> : null}
                    </div>
                  ))}
                  <ApiForm endpoint={`/api/admin/orders/${o.id}/allocate`} fields={[{ name: "note", label: "Note", type: "textarea", optional: true, wide: true }]}
                    submitLabel="Reserve these batches (first expiry, first out)" success="Inventory confirmed and stock reserved." />
                </>
              ) : (
                <div className="grid gap-6 sm:grid-cols-2">
                  <ApiForm
                    endpoint={`/api/admin/orders/${o.id}/review/${review}`}
                    extra={{ decision: "approve" }}
                    fields={[
                      // P5-A: an order with a payment schedule needs no figure (its advance is contractual and cannot be changed
                      // here); only a legacy order without one asks finance for the amount required before dispatch.
                      ...(review === "finance" && !o.payments?.schedule ? [{ name: "prepayment_required", label: `Verified payment required before dispatch (${o.currency})`, type: "money" as const, hint: `Legacy order without structured payment terms: 0 for none; at most ${formatMoney(o.total, o.currency)}.` }] : []),
                      { name: "note", label: "Note", type: "textarea", optional: true, wide: true },
                    ]}
                    submitLabel="Approve"
                    success="Approved."
                  />
                  <ApiForm endpoint={`/api/admin/orders/${o.id}/review/${review}`} extra={{ decision: "reject" }} variant="danger"
                    fields={[{ name: "note", label: "Reason for rejection", type: "textarea", wide: true }]} submitLabel="Reject order" success="Order rejected." />
                </div>
              )}
            </Panel>
          ) : null}
          <Panel title="Products and allocations" id="lines"><OrderLines order={o} /></Panel>
          {o.payment_records ? (
            <Panel title="Payments" id="payments">
              <SimpleTable rows={o.payment_records} minWidth={600} caption="Payments for this order" empty="No payments recorded."
                columns={[
                  { header: "Payment", cell: (p) => <Link href={`${authRoutes.adminPayments}/${p.id}`} className="font-semibold text-brand-800 hover:underline">{p.reference}</Link> },
                  { header: "Date", cell: (p) => formatDate(p.payment_date) },
                  { header: "Method", cell: (p) => <>{paymentMethodLabels[p.method]}<span className="block text-xs text-muted">{p.transaction_reference}</span></> },
                  { header: "Amount", align: "right", cell: (p) => formatMoney(p.amount, p.currency) },
                  { header: "Status", cell: (p) => <StatusPill label={paymentStatusLabels[p.status]} tone={paymentTone(p.status)} /> },
                ]} />
              {actions.includes("record_payment") ? (
                <details className="mt-5 rounded-2xl border border-line p-4">
                  <summary className="cursor-pointer text-sm font-semibold text-brand-900">Record a payment received</summary>
                  <div className="mt-4">
                    <ApiForm endpoint={`/api/admin/orders/${o.id}/payments`} multipart="payload" idempotent submitLabel="Record payment" success="Recorded. Another finance user must verify it."
                      fields={[
                        { name: "amount", label: `Amount (${o.currency})`, type: "money" },
                        { name: "payment_date", label: "Payment date", type: "date" },
                        { name: "method", label: "Method", type: "select", options: opts(paymentMethodLabels) },
                        { name: "transaction_reference", label: "Transaction reference" },
                        { name: "note", label: "Note", type: "textarea", optional: true, wide: true },
                        { name: "proof", label: "Supporting document", type: "file", optional: true, docTypes: [{ value: "bank_statement", label: "Bank statement extract" }, { value: "swift_copy", label: "SWIFT copy" }, { value: "other", label: "Other" }] },
                      ]} />
                  </div>
                </details>
              ) : null}
            </Panel>
          ) : null}
          {o.audit ? (
            <Panel title="Audit history" id="audit">
              <Timeline entries={o.audit.map((a) => ({ label: a.action, at: a.at, actor: a.actor }))} />
            </Panel>
          ) : null}
        </div>
        <aside className="min-w-0 space-y-6 lg:col-span-4">
          <Panel title="Approvals" id="approvals"><ApprovalProgress order={o} staff /></Panel>
          <Panel title="Payment" id="payment-summary"><PaymentSummaryPanel summary={o.payments} currency={o.currency} /></Panel>
          <Panel title="Shipments" id="shipments">
            {o.shipments.length ? (
              <ul className="space-y-2 text-sm">
                {o.shipments.map((s) => <li key={s.id}><Link href={`${authRoutes.adminShipments}/${s.id}`} className="font-semibold text-brand-800 hover:underline">{s.reference}</Link> · {shipmentStatusLabels[s.status]}</li>)}
              </ul>
            ) : <p className="text-sm text-muted">{o.status === "approved" ? "Ready for a shipment." : "Shipments open once every approval is given."}</p>}
            {actions.includes("create_shipment") ? (
              <div className="mt-4">
                <ApiForm endpoint={`/api/admin/orders/${o.id}/shipments`} redirectTo={`${authRoutes.adminShipments}/{id}`} idFrom="shipment.id" submitLabel="Create shipment"
                  fields={[{ name: "shipping_method", label: "Method", type: "select", optional: true, options: opts(shippingMethodLabels) }, { name: "carrier", label: "Carrier", optional: true }, { name: "eta", label: "Estimated arrival", type: "date", optional: true }]} />
              </div>
            ) : null}
          </Panel>
          <Panel title="Order terms" id="terms">
            <OrderTerms order={o} />
            <div className="mt-4"><DetailList rows={[["Created by", o.created_by], ["Created", formatDateTime(o.created_at)]]} /></div>
          </Panel>
          {amendments ? <ScheduleAmendmentsPanel orderId={o.id} currency={o.currency} data={amendments} /> : null}
          {actions.includes("cancel") ? (
            <Panel title="Cancel order" id="cancel">
              <ApiForm endpoint={`/api/admin/orders/${o.id}/cancel`} variant="danger" fields={[{ name: "reason", label: "Reason", type: "textarea", wide: true }]} submitLabel="Cancel order" success="Cancelled; reserved stock released." />
            </Panel>
          ) : null}
          <Panel title="History" id="history">
            <Timeline entries={o.history.map((h) => ({ label: orderStatusLabels[h.status] ?? h.status, at: h.at, note: h.note, actor: h.actor }))} />
          </Panel>
        </aside>
      </div>
    </AdminFrame>
  );
}
