import type { Metadata } from "next";
import Link from "next/link";
import { Suspense } from "react";

import { ApiForm } from "@/components/admin/ApiForm";
import { AdminFrame, FilterChips, pick } from "@/components/admin/Kit";
import { PageSkeleton } from "@/components/layout/PageSkeleton";
import { StatusPill } from "@/components/rfq/Display";
import { Notice } from "@/components/ui/Notice";
import { authRoutes } from "@/lib/auth/options";
import { backendGet, requireUser } from "@/lib/auth/server";
import { formatDate, formatDateTime } from "@/lib/portal/labels";
import type { Tone } from "@/lib/rfq/labels";
import { formatMoney } from "@/lib/rfq/money";

export const metadata: Metadata = { title: "Receivables", robots: { index: false, follow: false } };

type Status = "outstanding" | "partial" | "paid" | "overdue";
type Receivable = {
  order_id: string;
  reference: string;
  buyer: string;
  currency: string;
  total: string;
  balance: string;
  verified: string;
  paid_towards_balance: string;
  outstanding: string;
  delivered_at: string | null;
  due_at: string | null;
  days_overdue: number;
  status: Status;
  legacy: boolean;
  last_reminder_at: string | null;
  reminders: number;
};
type Report = {
  items: Receivable[];
  counts: Record<Status, number>;
  totals: Record<string, { outstanding: string; overdue: string; orders_open: number }>;
  due_days: number | null;
  due_period_configured: boolean;
  can_remind: boolean;
};

const LABELS: Record<Status, string> = { outstanding: "Outstanding", partial: "Partly paid", paid: "Paid", overdue: "Overdue" };
const TONE: Record<Status, Tone> = { outstanding: "action", partial: "info", paid: "success", overdue: "danger" };

export default function ReceivablesPage({ searchParams }: PageProps<"/admin/receivables">) {
  return (
    <Suspense fallback={<PageSkeleton label="Loading receivables…" />}>
      <Receivables searchParams={searchParams} />
    </Suspense>
  );
}

async function Receivables({ searchParams }: { searchParams: PageProps<"/admin/receivables">["searchParams"] }) {
  const me = await requireUser({ next: authRoutes.adminReceivables, staff: true, module: "payments" });
  const params = await searchParams;
  const status = Object.hasOwn(LABELS, pick(params.status)) ? pick(params.status) : "";
  const data = await backendGet<Report>(`/api/admin/receivables${status ? `?status=${status}` : ""}`);
  if (!data) return null;
  const all = Object.values(data.counts).reduce((a, b) => a + b, 0);

  return (
    <AdminFrame me={me} section="payments" title="Receivables after delivery"
      header={
        <div className="mt-3 flex flex-wrap gap-4 text-sm">
          <Link href={authRoutes.adminPayments} className="font-semibold text-brand-800 hover:underline">Payments</Link>
          <a href={`/api/admin/receivables?format=csv${status ? `&status=${status}` : ""}`} className="font-semibold text-brand-800 hover:underline">Download CSV</a>
        </div>
      }>
      <p className="max-w-3xl text-sm text-muted">
        The balance still owed on delivered orders, from verified payments only (net of refunds paid out). Pending payments are not counted.
      </p>
      {!data.due_period_configured ? (
        <div className="mt-4 max-w-3xl">
          <Notice tone="info" title="No due period is configured">
            The number of days after delivery by which the balance is due has not been decided, so no balance is shown as overdue.
            Once the business sets it (setting <code>RECEIVABLE_DUE_DAYS</code>), due dates and overdue balances appear here.
          </Notice>
        </div>
      ) : (
        <p className="mt-3 text-sm">Balances are due {data.due_days} days after delivery.</p>
      )}
      <ul className="mt-4 flex flex-wrap gap-4 text-sm">
        {Object.entries(data.totals).map(([code, t]) => (
          <li key={code} className="rounded-2xl border border-line bg-white px-4 py-3">
            <span className="font-semibold">{formatMoney(t.outstanding, code)}</span> outstanding on {t.orders_open} order{t.orders_open === 1 ? "" : "s"}
            {data.due_period_configured ? <> · {formatMoney(t.overdue, code)} overdue</> : null}
          </li>
        ))}
      </ul>
      <div className="mt-5">
        <FilterChips base={authRoutes.adminReceivables} param="status" current={status}
          options={[{ value: "", label: "All", count: all }, ...(Object.keys(LABELS) as Status[]).map((s) => ({ value: s, label: LABELS[s], count: data.counts[s] ?? 0 }))]} />
      </div>
      {data.items.length === 0 ? (
        <p className="mt-6 rounded-3xl border border-dashed border-line bg-white px-5 py-10 text-center text-sm text-muted">No delivered orders in this view.</p>
      ) : (
        <ul className="mt-5 space-y-4">
          {data.items.map((r) => (
            <li key={r.order_id} className="rounded-3xl border border-line bg-white p-5 shadow-[var(--shadow-card)]">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div className="min-w-0">
                  <Link href={`${authRoutes.adminOrders}/${r.order_id}`} className="font-semibold text-brand-800 hover:underline">{r.reference}</Link>
                  <span className="text-sm text-muted"> · {r.buyer}{r.legacy ? " · legacy terms" : ""}</span>
                  <p className="mt-1 text-sm">
                    Owed <strong>{formatMoney(r.outstanding, r.currency)}</strong> of the {formatMoney(r.balance, r.currency)} balance
                    {" "}(order total {formatMoney(r.total, r.currency)}, verified {formatMoney(r.verified, r.currency)}).
                  </p>
                  <p className="mt-1 text-xs text-muted">
                    Delivered {r.delivered_at ? formatDate(r.delivered_at) : "unknown"}
                    {r.due_at ? ` · due ${formatDate(r.due_at)}` : ""}{r.days_overdue ? ` · ${r.days_overdue} days overdue` : ""}
                    {r.reminders ? ` · ${r.reminders} reminder${r.reminders === 1 ? "" : "s"}, last ${formatDateTime(r.last_reminder_at)}` : ""}
                  </p>
                </div>
                <StatusPill label={LABELS[r.status]} tone={TONE[r.status]} />
              </div>
              {data.can_remind && r.status !== "paid" ? (
                <div className="mt-4 max-w-xl border-t border-line pt-4">
                  <ApiForm endpoint={`/api/admin/orders/${r.order_id}/balance-reminder`} submitLabel="Send balance reminder" variant="secondary"
                    success="Reminder sent to the buyer." confirm={`Send ${r.buyer} a reminder of the open balance on ${r.reference}?`}
                    fields={[{ name: "note", label: "Note to the buyer", type: "textarea", optional: true, wide: true }]} />
                </div>
              ) : null}
            </li>
          ))}
        </ul>
      )}
    </AdminFrame>
  );
}
