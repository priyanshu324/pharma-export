import type { Metadata } from "next";
import Link from "next/link";
import { Suspense } from "react";

import { ApiForm } from "@/components/admin/ApiForm";
import { AdminFrame, FilterChips, Pager, pageOf, pick } from "@/components/admin/Kit";
import { ExportLink, ListToolbar, exportHref } from "@/components/admin/Manage";
import { PageSkeleton } from "@/components/layout/PageSkeleton";
import { RecordSearch } from "@/components/ops/RecordSearch";
import { DocumentList, StatusPill } from "@/components/rfq/Display";
import { authRoutes } from "@/lib/auth/options";
import { backendGet, requireUser } from "@/lib/auth/server";
import { paymentMethodLabels, paymentStatusLabels, paymentTone } from "@/lib/ops/labels";
import { isFiltered, paymentSearch, readSearch, searchEntries, searchQuery } from "@/lib/ops/search";
import type { Paged, Payment } from "@/lib/ops/types";
import { formatDate, formatDateTime } from "@/lib/portal/labels";
import { formatMoney } from "@/lib/rfq/money";

export const metadata: Metadata = { title: "Payments", robots: { index: false, follow: false } };

export default function AdminPaymentsPage({ searchParams }: PageProps<"/admin/payments">) {
  return (
    <Suspense fallback={<PageSkeleton label="Loading payments…" />}>
      <Payments searchParams={searchParams} />
    </Suspense>
  );
}

async function Payments({ searchParams }: { searchParams: PageProps<"/admin/payments">["searchParams"] }) {
  const me = await requireUser({ next: authRoutes.adminPayments, staff: true, module: "payments" });
  const params = await searchParams;
  const status = Object.hasOwn(paymentStatusLabels, pick(params.status)) ? pick(params.status) : "";
  const page = pageOf(params.page);
  const filters = readSearch(params, paymentSearch);
  const filtered = isFiltered(filters);
  const data = await backendGet<Paged<Payment>>(`/api/admin/payments?${searchQuery(filters, { status, page })}`);
  if (!data) return null;
  const counts = data.status_counts ?? {};
  const full = await Promise.all(
    data.items.map(async (p) => (p.status === "pending_verification" ? ((await backendGet<{ payment: Payment }>(`/api/admin/payments/${p.id}`))?.payment ?? p) : p)),
  );
  return (
    <AdminFrame me={me} section="payments" title="Payments and reconciliation">
      <div className="mb-5">
        <ListToolbar description={<>Reconcile each payment against the bank statement. Verify it only with the bank&apos;s own reference; whoever recorded a payment cannot verify it. Balances owed after delivery are under <Link href={authRoutes.adminReceivables} className="font-semibold text-brand-800 hover:underline">Receivables</Link>.</>}
          actions={<ExportLink me={me} module="payments" href={exportHref("/api/admin/exports/payments", { status, ...searchEntries(filters) })} />} />
      </div>
      <div className="mb-5">
        <RecordSearch action={authRoutes.adminPayments} filters={filters} spec={paymentSearch} status={status} filtered={filtered}
          textLabel="Payment, transaction or bank reference, order or buyer" textPlaceholder="PAY-2026-00001, a SWIFT or UTR reference, SO-2026-00001…" />
      </div>
      <FilterChips base={authRoutes.adminPayments} param="status" current={status} extra={searchEntries(filters)}
        options={[{ value: "", label: "All", count: Object.values(counts).reduce((a, b) => a + b, 0) },
          ...Object.entries(paymentStatusLabels).map(([value, label]) => ({ value, label, count: counts[value] ?? 0 }))]} />
      <p className="mt-5 text-sm text-muted" aria-live="polite">{data.total.toLocaleString("en")} payment{data.total === 1 ? "" : "s"}{filtered ? " match this search" : ""}.</p>
      <ul className="mt-3 space-y-4">
        {full.map((p) => (
          <li key={p.id} className="rounded-3xl border border-line bg-white p-5 shadow-[var(--shadow-card)]">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div className="min-w-0">
                <p className="font-semibold text-ink">
                  <Link href={`${authRoutes.adminPayments}/${p.id}`} className="text-brand-800 hover:underline">{p.reference}</Link> · {formatMoney(p.amount, p.currency)}
                </p>
                <p className="text-sm text-muted">
                  <Link href={`${authRoutes.adminOrders}/${p.order.id}`} className="font-semibold text-brand-800 hover:underline">{p.order.reference}</Link> · {p.buyer} · {paymentMethodLabels[p.method]} {p.transaction_reference} · paid {formatDate(p.payment_date)}
                </p>
                <p className="text-xs text-muted">Reported by {p.source === "buyer" ? "the buyer" : p.recorded_by} on {formatDateTime(p.created_at)}{p.note ? ` · ${p.note}` : ""}</p>
                {p.verification ? <p className="mt-1 text-xs text-ink">Verified by {p.verification.by} · bank reference {p.verification.bank_reference} · received {formatDate(p.received_on)}</p> : null}
                {p.rejection_reason ? <p className="mt-1 text-xs text-red-800">Not confirmed: {p.rejection_reason}</p> : null}
              </div>
              <StatusPill label={paymentStatusLabels[p.status]} tone={paymentTone(p.status)} />
            </div>
            {p.documents.length ? <div className="mt-4"><DocumentList documents={p.documents} hrefBase={`/api/admin/payments/${p.id}/documents`} /></div> : null}
            {p.status === "pending_verification" ? (
              p.can_verify ? (
                <div className="mt-5 grid gap-6 border-t border-line pt-5 lg:grid-cols-2">
                  <ApiForm endpoint={`/api/admin/payments/${p.id}/verify`} submitLabel="Verify against bank" success="Payment verified."
                    fields={[{ name: "bank_reference", label: "Bank statement or credit reference" }, { name: "received_on", label: "Received on", type: "date" },
                      { name: "note", label: "Note", type: "textarea", optional: true, wide: true }]} />
                  <ApiForm endpoint={`/api/admin/payments/${p.id}/reject`} variant="danger" submitLabel="Not received" success="Marked as not confirmed."
                    fields={[{ name: "reason", label: "Reason", type: "textarea", wide: true }]} />
                </div>
              ) : p.review_blocked ? <p role="note" className="mt-4 rounded-2xl border border-amber-300/70 bg-amber-50 p-3 text-sm text-amber-950">{p.review_blocked}</p>
                : <p className="mt-4 text-sm text-muted">Waiting for another finance user to verify it.</p>
            ) : null}
          </li>
        ))}
      </ul>
      {full.length === 0 ? <p className="mt-6 text-center text-sm text-muted">{filtered ? "No payments match this search." : "No payments in this view."}</p> : null}
      <Pager page={page} pages={Math.max(1, Math.ceil(data.total / data.page_size))} href={(p) => `${authRoutes.adminPayments}?${searchQuery(filters, { status, page: p })}`} />
    </AdminFrame>
  );
}
