import type { Metadata } from "next";
import { Lock } from "lucide-react";
import { Suspense } from "react";

import { Panel } from "@/components/account/PortalHeader";
import { AdminFrame, Stat, pick } from "@/components/admin/Kit";
import { AccessDenied } from "@/components/admin/Manage";
import { PageSkeleton } from "@/components/layout/PageSkeleton";
import { NotificationsPanel } from "@/components/portal/NotificationsPanel";
import { authRoutes } from "@/lib/auth/options";
import { backendGet, requireUser } from "@/lib/auth/server";
import type { PortalNotification } from "@/lib/auth/types";
import { orderStatusLabels, shipmentStatusLabels } from "@/lib/ops/labels";
import { numberFormat } from "@/lib/portal/labels";
import { formatMoney } from "@/lib/rfq/money";

export const metadata: Metadata = { title: "Admin dashboard", robots: { index: false, follow: false } };

type Money = Record<string, string>;
type Dashboard = {
  generated_at: string;
  buyers?: { total: number; pending_approval: number; approved: number };
  inventory?: { active_products: number; total_batches: number; batches_in_stock: number; available_by_unit: Record<string, number>; reserved_units: number;
    alerts: Record<string, number>; near_expiry_days: number };
  sales?: { pending_rfqs: number; unassigned_rfqs: number; pending_quotations: number; quotations_awaiting_approval: number };
  orders?: { active: number; by_status: Record<string, number> };
  shipments?: { in_progress: number; delayed: number; by_status: Record<string, number> };
  finance?: { order_value: Money; verified_payments: Money; pending_verification: Money; outstanding: Money; verified_last_30_days: Money; payments_to_verify: number };
};

const money = (m: Money) => (Object.keys(m).length ? Object.entries(m).map(([c, v]) => formatMoney(v, c)).join(" · ") : "—");

export default function DashboardPage({ searchParams }: PageProps<"/admin/dashboard">) {
  return (
    <Suspense fallback={<PageSkeleton label="Loading the dashboard…" />}>
      <AdminDashboard searchParams={searchParams} />
    </Suspense>
  );
}

async function AdminDashboard({ searchParams }: { searchParams: PageProps<"/admin/dashboard">["searchParams"] }) {
  const me = await requireUser({ next: authRoutes.adminDashboard, staff: true, permissions: ["admin:access"] });
  const denied = pick((await searchParams).denied);
  const [d, notes] = await Promise.all([
    backendGet<Dashboard>("/api/admin/dashboard"),
    backendGet<{ items: PortalNotification[]; unread: number }>("/api/admin/notifications?page_size=8"),
  ]);
  if (!d) return null;
  const inv = d.inventory;
  const alertTiles: [string, string][] = inv
    ? [["low_stock", "Low stock"], ["near_expiry", `Expiring within ${inv.near_expiry_days} days`], ["expired", "Expired with stock"],
       ["unreleased", "Awaiting release"], ["quarantined", "Blocked or quarantined"], ["discrepancies", "Stock discrepancies"]]
    : [];
  return (
    <AdminFrame me={me} section="overview" title="Dashboard">
      {denied ? <div className="mb-6"><AccessDenied what={denied === "page" ? "that page" : `the ${denied} module`} /></div> : null}
      <div className="grid gap-6 lg:grid-cols-12">
        <div className="min-w-0 space-y-6 lg:col-span-8">
          {d.buyers ? (
            <Panel title="Buyers" id="buyers">
              <div className="grid gap-3 sm:grid-cols-3">
                <Stat label="Buyer companies" value={d.buyers.total} href={authRoutes.adminBuyers} />
                <Stat label="Awaiting approval" value={d.buyers.pending_approval} href={`${authRoutes.adminBuyers}?status=pending`} tone={d.buyers.pending_approval ? "warn" : undefined} />
                <Stat label="Approved" value={d.buyers.approved} href={`${authRoutes.adminBuyers}?status=approved`} />
              </div>
            </Panel>
          ) : null}
          {inv ? (
            <Panel title="Inventory" id="inventory" description="Available means released, in date and unreserved.">
              <div className="grid gap-3 sm:grid-cols-4">
                <Stat label="Active products" value={inv.active_products} href={authRoutes.adminProducts} />
                <Stat label="Batches with stock" value={`${inv.batches_in_stock} of ${inv.total_batches}`} href={authRoutes.adminInventory} />
                <Stat label="Available" value={Object.entries(inv.available_by_unit).map(([u, n]) => `${numberFormat.format(n)} ${u}`).join(", ") || "0"} />
                <Stat label="Reserved units" value={numberFormat.format(inv.reserved_units)} />
              </div>
              <h3 className="mt-6 text-sm font-semibold text-brand-900">Alerts</h3>
              <div className="mt-3 grid gap-3 sm:grid-cols-3">
                {alertTiles.map(([k, label]) => (
                  <Stat key={k} label={label} value={inv.alerts[k] ?? 0} href={`${authRoutes.adminInventory}#alerts`} tone={inv.alerts[k] ? "warn" : undefined} />
                ))}
              </div>
            </Panel>
          ) : null}
          {d.sales ? (
            <Panel title="RFQs and quotations" id="sales">
              <div className="grid gap-3 sm:grid-cols-4">
                <Stat label="Pending RFQs" value={d.sales.pending_rfqs} href={authRoutes.adminRfqs} />
                <Stat label="Unassigned RFQs" value={d.sales.unassigned_rfqs} href={`${authRoutes.adminRfqs}?assigned=unassigned`} tone={d.sales.unassigned_rfqs ? "warn" : undefined} />
                <Stat label="Open quotations" value={d.sales.pending_quotations} href={authRoutes.adminQuotations} />
                <Stat label="Quotations awaiting approval" value={d.sales.quotations_awaiting_approval} href={`${authRoutes.adminQuotations}?status=pending_approval`} />
              </div>
            </Panel>
          ) : null}
          {d.orders || d.shipments ? (
            <Panel title="Orders and shipments" id="orders">
              <div className="grid gap-3 sm:grid-cols-3">
                {d.orders ? <Stat label="Active orders" value={d.orders.active} href={authRoutes.adminOrders} /> : null}
                {d.shipments ? <Stat label="Shipments in progress" value={d.shipments.in_progress} href={authRoutes.adminShipments} /> : null}
                {d.shipments ? <Stat label="Delayed shipments" value={d.shipments.delayed} href={`${authRoutes.adminShipments}?status=delayed`} tone={d.shipments.delayed ? "warn" : undefined} /> : null}
              </div>
              {d.orders ? (
                <ul className="mt-5 flex flex-wrap gap-x-5 gap-y-1 text-sm text-muted">
                  {Object.entries(d.orders.by_status).map(([s, n]) => <li key={s}>{orderStatusLabels[s] ?? s}: <strong className="text-ink">{n}</strong></li>)}
                </ul>
              ) : null}
              {d.shipments ? (
                <ul className="mt-2 flex flex-wrap gap-x-5 gap-y-1 text-sm text-muted">
                  {Object.entries(d.shipments.by_status).map(([s, n]) => <li key={s}>{shipmentStatusLabels[s] ?? s}: <strong className="text-ink">{n}</strong></li>)}
                </ul>
              ) : null}
            </Panel>
          ) : null}
          {d.finance ? (
            <Panel title="Finance" id="finance" description="Only verified payments count as received.">
              <div className="grid gap-3 sm:grid-cols-3">
                <Stat label="Open order value" value={money(d.finance.order_value)} />
                <Stat label="Verified payments" value={money(d.finance.verified_payments)} />
                <Stat label="Outstanding" value={money(d.finance.outstanding)} />
                <Stat label="Awaiting verification" value={money(d.finance.pending_verification)} href={`${authRoutes.adminPayments}?status=pending_verification`} />
                <Stat label="Payments to verify" value={d.finance.payments_to_verify} href={`${authRoutes.adminPayments}?status=pending_verification`} tone={d.finance.payments_to_verify ? "warn" : undefined} />
                <Stat label="Verified in the last 30 days" value={money(d.finance.verified_last_30_days)} />
              </div>
            </Panel>
          ) : null}
        </div>
        <aside className="min-w-0 space-y-6 lg:col-span-4">
          <Panel title="Notifications" id="notifications" description={notes?.unread ? `${notes.unread} unread` : undefined}>
            <NotificationsPanel initial={notes?.items ?? []} unread={notes?.unread ?? 0} base="/api/admin/notifications" />
          </Panel>
          <Panel title="Your access" id="access" description="Every action is checked again on the server.">
            <ul className="space-y-1.5 text-sm">
              {me.user.permissions.map((p) => (
                <li key={p} className="flex gap-2 text-ink"><Lock className="mt-0.5 h-4 w-4 shrink-0 text-accent-600" aria-hidden="true" />{p}</li>
              ))}
            </ul>
          </Panel>
        </aside>
      </div>
    </AdminFrame>
  );
}
