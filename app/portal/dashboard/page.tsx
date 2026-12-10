import type { Metadata } from "next";
import Link from "next/link";
import { redirect } from "next/navigation";
import { ArrowRight, ClipboardList, FileText, PackageCheck, Pill, Truck } from "lucide-react";
import { Suspense, type ReactNode } from "react";

import { DetailList, Panel, PortalHeader } from "@/components/account/PortalHeader";
import { StatusBadge } from "@/components/auth/StatusBadge";
import { PageSkeleton } from "@/components/layout/PageSkeleton";
import { NotificationsPanel } from "@/components/portal/NotificationsPanel";
import { PortalLocked } from "@/components/portal/PortalLocked";
import { Container } from "@/components/ui/Container";
import { authRoutes } from "@/lib/auth/options";
import { backendGet } from "@/lib/auth/server";
import type { Dashboard } from "@/lib/auth/types";
import {
  formatDate,
  formatDateTime,
  numberFormat,
  orderStatusLabels,
  quotationStatusLabels,
  responseStatusLabels,
  rfqStatusLabels,
  shipmentStatusLabels,
} from "@/lib/portal/labels";
import { portalTabs, requirePortal } from "@/lib/portal/server";

export const metadata: Metadata = { title: "Buyer dashboard", robots: { index: false, follow: false } };

export default function DashboardPage() {
  return (
    <Suspense fallback={<PageSkeleton label="Loading your dashboard…" />}>
      <DashboardContent />
    </Suspense>
  );
}

async function DashboardContent() {
  const { me, denied } = await requirePortal(authRoutes.dashboard);
  if (me.user.is_staff) redirect(authRoutes.admin);
  const data = denied ? null : await backendGet<Dashboard>("/api/portal/dashboard");

  return (
    <>
      <PortalHeader me={me} eyebrow="Buyer portal" title={`Welcome, ${me.user.full_name.split(" ")[0]}`} tabs={portalTabs(me, "dashboard")} />
      <Container className="py-10 sm:py-14">
        {denied || !data ? <PortalLocked me={me} message={denied ?? "The portal is not available."} /> : <DashboardBody data={data} />}
      </Container>
    </>
  );
}

function DashboardBody({ data }: { data: Dashboard }) {
  const { counts, organization: org } = data;
  const stats = [
    { label: "Pending RFQs", value: counts.pending_rfqs, Icon: ClipboardList },
    { label: "Open quotations", value: counts.open_quotations, Icon: FileText },
    { label: "Active orders", value: counts.active_orders, Icon: PackageCheck },
    { label: "Shipments in progress", value: counts.shipments_in_progress, Icon: Truck },
  ];

  return (
    <div className="grid gap-6 lg:grid-cols-12">
      <div className="min-w-0 space-y-6 lg:col-span-8">
        <section aria-label="Summary">
          <ul className="grid grid-cols-2 gap-3 sm:grid-cols-4">
            {stats.map(({ label, value, Icon }) => (
              <li key={label} className="rounded-2xl border border-line bg-white p-4 shadow-[var(--shadow-card)]">
                <Icon className="h-5 w-5 text-accent-600" aria-hidden="true" />
                <p className="mt-3 text-3xl font-extrabold tracking-tight text-brand-900">{numberFormat.format(value)}</p>
                <p className="text-sm text-muted">{label}</p>
              </li>
            ))}
          </ul>
        </section>

        <Panel title="Recent quotations" id="quotations">
          <ActivityList
            empty="No quotations yet. Quotations you receive for your requests will appear here."
            rows={data.recent_quotations.map((q) => ({
              key: q.id,
              primary: q.reference,
              href: `${authRoutes.quotations}/${q.id}`,
              status: quotationStatusLabels[q.status as keyof typeof quotationStatusLabels] ?? q.status,
              detail: q.valid_until ? `Valid until ${formatDate(q.valid_until)}` : undefined,
              when: q.updated_at,
            }))}
          />
        </Panel>

        <div className="grid gap-6 md:grid-cols-2">
          <Panel title="Active orders" id="orders">
            <ActivityList
              empty="No active orders."
              rows={data.active_orders.map((o) => ({
                key: o.id,
                primary: o.reference,
                status: orderStatusLabels[o.status] ?? o.status,
                when: o.updated_at,
              }))}
            />
          </Panel>
          <Panel title="Pending RFQs" id="rfqs" description={<Link href={authRoutes.rfqNew} className="font-semibold text-brand-800 underline-offset-2 hover:underline">New request for quotation</Link>}>
            <ActivityList
              empty="No requests for quotation awaiting a response."
              rows={data.pending_rfqs.map((r) => ({
                key: r.id,
                primary: r.reference,
                href: `${authRoutes.rfqs}/${r.id}`,
                status: responseStatusLabels[r.response_status as keyof typeof responseStatusLabels] ?? rfqStatusLabels[r.status as keyof typeof rfqStatusLabels] ?? r.status,
                detail: `${r.item_count} ${r.item_count === 1 ? "item" : "items"}`,
                when: r.updated_at,
              }))}
            />
          </Panel>
        </div>

        <Panel title="Recent shipment updates" id="shipments">
          <ActivityList
            empty="No shipments yet. Tracking updates for your orders will appear here."
            rows={data.shipment_updates.map((s) => ({
              key: s.id,
              primary: s.reference,
              status: shipmentStatusLabels[s.status] ?? s.status,
              detail:
                [s.last_event?.description, s.last_event?.location, s.eta ? `ETA ${formatDate(s.eta)}` : null].filter(Boolean).join(" · ") ||
                undefined,
              when: s.last_event?.at ?? s.updated_at,
            }))}
          />
        </Panel>
      </div>

      <aside className="min-w-0 space-y-6 lg:col-span-4" aria-label="Company and notifications">
        <Panel title="Your company" id="company">
          <div className="mb-4">
            <StatusBadge status={org.verification_status} />
          </div>
          <DetailList
            rows={[
              ["Company", org.legal_name],
              ["Market", org.market ?? "—"],
              ["Approved", formatDateTime(org.approved_at)],
            ]}
          />
        </Panel>

        <Panel title="Catalogue for your market" id="catalogue">
          <p className="flex items-start gap-3 text-sm text-ink">
            <Pill className="mt-0.5 h-5 w-5 shrink-0 text-accent-600" aria-hidden="true" />
            <span>
              <strong className="text-brand-900">{numberFormat.format(counts.eligible_products)}</strong> products are offered for{" "}
              {org.market ?? "your market"}; <strong className="text-brand-900">{numberFormat.format(counts.products_with_batches)}</strong> have
              released batches available now.
            </span>
          </p>
          <Link
            href={`${authRoutes.catalogue}?available=true`}
            className="mt-4 inline-flex items-center gap-1.5 text-sm font-semibold text-brand-800 underline-offset-2 hover:underline"
          >
            Browse available products <ArrowRight className="h-4 w-4" aria-hidden="true" />
          </Link>
        </Panel>

        <Panel title="Notifications" id="notifications" description={counts.unread_notifications ? `${counts.unread_notifications} unread` : undefined}>
          <NotificationsPanel initial={data.notifications} unread={counts.unread_notifications} />
        </Panel>
      </aside>
    </div>
  );
}

type Row = { key: string; primary: string; status: string; detail?: string; when: string; href?: string };

function ActivityList({ rows, empty }: { rows: Row[]; empty: ReactNode }) {
  if (!rows.length) return <p className="text-sm text-muted">{empty}</p>;
  return (
    <ul className="divide-y divide-line text-sm">
      {rows.map((r) => (
        <li key={r.key} className="flex flex-col gap-1 py-3 first:pt-0 last:pb-0 sm:flex-row sm:items-center sm:justify-between sm:gap-4">
          <span className="min-w-0">
            {r.href ? (
              <Link href={r.href} className="block font-semibold text-brand-800 underline-offset-2 hover:underline">{r.primary}</Link>
            ) : (
              <span className="block font-semibold text-ink">{r.primary}</span>
            )}
            {r.detail ? <span className="block break-words text-muted">{r.detail}</span> : null}
          </span>
          <span className="shrink-0 text-left sm:text-right">
            <span className="block font-medium text-brand-800">{r.status}</span>
            <span className="block text-xs text-muted">{formatDateTime(r.when)}</span>
          </span>
        </li>
      ))}
    </ul>
  );
}
