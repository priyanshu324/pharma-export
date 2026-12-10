import type { Metadata } from "next";
import Link from "next/link";
import { notFound, redirect } from "next/navigation";
import { ArrowLeft } from "lucide-react";
import { Suspense } from "react";

import { Panel } from "@/components/account/PortalHeader";
import { ApiForm } from "@/components/admin/ApiForm";
import { BuyerFrame, SimpleTable } from "@/components/admin/Kit";
import { PageSkeleton } from "@/components/layout/PageSkeleton";
import { ApprovalProgress, OrderLines, OrderTerms, PaymentSummaryPanel } from "@/components/ops/OrderParts";
import { StatusPill, Timeline } from "@/components/rfq/Display";
import { authRoutes } from "@/lib/auth/options";
import { buyerOrderStatus, opts, orderTone, paymentMethodLabels, paymentStatusLabels, paymentTone, shipmentStatusLabels } from "@/lib/ops/labels";
import type { Order, Payment } from "@/lib/ops/types";
import { formatDate } from "@/lib/portal/labels";
import { portalGet, requirePortal } from "@/lib/portal/server";
import { formatMoney } from "@/lib/rfq/money";

export const metadata: Metadata = { title: "Order", robots: { index: false, follow: false } };
export const instant = false;

export default function OrderPage({ params }: PageProps<"/portal/orders/[id]">) {
  return (
    <Suspense fallback={<PageSkeleton label="Loading the order…" />}>
      <OrderView params={params} />
    </Suspense>
  );
}

async function OrderView({ params }: { params: PageProps<"/portal/orders/[id]">["params"] }) {
  const { id } = await params;
  const { me, denied } = await requirePortal(`${authRoutes.orders}/${id}`);
  if (me.user.is_staff) redirect(`${authRoutes.adminOrders}/${id}`);
  const data = denied ? null : await portalGet<{ order: Order & { payment_records: Payment[]; allowed_actions: string[] } }>(`/api/portal/orders/${encodeURIComponent(id)}`);
  if (!denied && !data) notFound();
  const o = data?.order;
  return (
    <BuyerFrame
      me={me}
      section="orders"
      eyebrow="Order"
      title={o?.reference ?? "Order"}
      denied={denied}
      header={o ? <div className="mt-4"><StatusPill label={buyerOrderStatus(o.status)} tone={orderTone(o.status)} /></div> : null}
    >
      {o ? (
        <>
          <Link href={authRoutes.orders} className="inline-flex items-center gap-1.5 text-sm font-semibold text-brand-800 hover:underline">
            <ArrowLeft className="h-4 w-4" aria-hidden="true" /> Back to orders
          </Link>
          <div className="mt-6 grid gap-6 lg:grid-cols-12">
            <div className="min-w-0 space-y-6 lg:col-span-8">
              <Panel title="Products" id="lines">
                <OrderLines order={o} />
              </Panel>
              <Panel title="Payments" id="payments">
                <SimpleTable
                  rows={o.payment_records}
                  minWidth={560}
                  caption="Payments for this order"
                  empty="No payments recorded yet."
                  columns={[
                    { header: "Reference", cell: (p) => <>{p.reference}<span className="block text-xs text-muted">{p.transaction_reference}</span></> },
                    { header: "Paid on", cell: (p) => formatDate(p.payment_date) },
                    { header: "Method", cell: (p) => paymentMethodLabels[p.method] },
                    { header: "Amount", align: "right", cell: (p) => formatMoney(p.amount, p.currency) },
                    {
                      header: "Status",
                      cell: (p) => (
                        <>
                          <StatusPill label={paymentStatusLabels[p.status]} tone={paymentTone(p.status)} />
                          {p.rejection_reason ? <span className="mt-1 block text-xs text-red-800">{p.rejection_reason}</span> : null}
                        </>
                      ),
                    },
                  ]}
                />
                {o.allowed_actions.includes("report_payment") ? (
                  <div className="mt-6 border-t border-line pt-6">
                    <h3 className="font-semibold text-brand-900">Report a payment</h3>
                    <p className="mt-1 text-sm text-muted">Tell us about a transfer you have made and attach the payment advice. Our finance team confirms it with the bank.</p>
                    <div className="mt-4">
                      <ApiForm
                        endpoint={`/api/portal/orders/${o.id}/payments`}
                        multipart="payload" idempotent
                        submitLabel="Report payment"
                        success="Thank you. Our finance team will confirm the payment with the bank."
                        fields={[
                          { name: "amount", label: `Amount (${o.currency})`, type: "money", hint: `Not yet reported: ${formatMoney(o.payments.unreported, o.currency)}` },
                          { name: "payment_date", label: "Payment date", type: "date" },
                          { name: "method", label: "Method", type: "select", options: opts(paymentMethodLabels) },
                          { name: "transaction_reference", label: "Bank transaction reference" },
                          { name: "note", label: "Note", type: "textarea", optional: true, wide: true },
                          { name: "proof", label: "Payment advice or SWIFT copy", type: "file", docTypes: [{ value: "payment_advice", label: "Payment advice" }, { value: "swift_copy", label: "SWIFT copy" }] },
                        ]}
                      />
                    </div>
                  </div>
                ) : null}
              </Panel>
            </div>
            <aside className="min-w-0 space-y-6 lg:col-span-4">
              <Panel title="Confirmation" id="approvals"><ApprovalProgress order={o} staff={false} /></Panel>
              <Panel title="Payment status" id="summary"><PaymentSummaryPanel summary={o.payments} currency={o.currency} /></Panel>
              {o.shipments.length ? (
                <Panel title="Shipments" id="shipments">
                  <ul className="space-y-2 text-sm">
                    {o.shipments.map((s) => (
                      <li key={s.id}>
                        <Link href={`${authRoutes.shipments}/${s.id}`} className="font-semibold text-brand-800 hover:underline">{s.reference}</Link> · {shipmentStatusLabels[s.status]}
                        {s.eta ? <span className="text-muted"> · ETA {formatDate(s.eta)}</span> : null}
                      </li>
                    ))}
                  </ul>
                </Panel>
              ) : null}
              <Panel title="Terms" id="terms"><OrderTerms order={o} /></Panel>
              <Panel title="History" id="history">
                <Timeline entries={o.history.map((h) => ({ label: buyerOrderStatus(h.status), at: h.at, note: h.note }))} />
              </Panel>
            </aside>
          </div>
        </>
      ) : null}
    </BuyerFrame>
  );
}
