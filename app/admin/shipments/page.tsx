import type { Metadata } from "next";
import { Suspense } from "react";

import { AdminFrame, FilterChips, Pager, RowLink, SimpleTable, pageOf, pick } from "@/components/admin/Kit";
import { ExportLink, ListToolbar, exportHref } from "@/components/admin/Manage";
import { PageSkeleton } from "@/components/layout/PageSkeleton";
import { RecordSearch } from "@/components/ops/RecordSearch";
import { StatusPill } from "@/components/rfq/Display";
import { authRoutes } from "@/lib/auth/options";
import { backendGet, requireUser } from "@/lib/auth/server";
import { shipmentStatusLabels, shipmentTone } from "@/lib/ops/labels";
import { isFiltered, readSearch, searchEntries, searchQuery, shipmentSearch } from "@/lib/ops/search";
import type { Paged, Shipment } from "@/lib/ops/types";
import { formatDate } from "@/lib/portal/labels";

export const metadata: Metadata = { title: "Shipments", robots: { index: false, follow: false } };

export default function AdminShipmentsPage({ searchParams }: PageProps<"/admin/shipments">) {
  return (
    <Suspense fallback={<PageSkeleton label="Loading shipments…" />}>
      <Shipments searchParams={searchParams} />
    </Suspense>
  );
}

async function Shipments({ searchParams }: { searchParams: PageProps<"/admin/shipments">["searchParams"] }) {
  const me = await requireUser({ next: authRoutes.adminShipments, staff: true, module: "shipments" });
  const params = await searchParams;
  const status = Object.hasOwn(shipmentStatusLabels, pick(params.status)) ? pick(params.status) : "";
  const page = pageOf(params.page);
  const filters = readSearch(params, shipmentSearch);
  const filtered = isFiltered(filters);
  const data = await backendGet<Paged<Shipment & { order: string; buyer: string }>>(`/api/admin/shipments?${searchQuery(filters, { status, page })}`);
  if (!data) return null;
  const counts = data.status_counts ?? {};
  return (
    <AdminFrame me={me} section="shipments" title="Shipments">
      <div className="mb-5">
        <ListToolbar description="Operations creates shipments for approved orders and records documents, tracking and delivery."
          actions={<ExportLink me={me} module="shipments" href={exportHref("/api/admin/exports/shipments", { status, ...searchEntries(filters) })} />} />
      </div>
      <div className="mb-5">
        <RecordSearch action={authRoutes.adminShipments} filters={filters} spec={shipmentSearch} status={status} filtered={filtered}
          textLabel="Shipment or tracking reference, carrier, order or buyer" textPlaceholder="SH-2026-00001, an air waybill number, SO-2026-00001…" />
      </div>
      <FilterChips base={authRoutes.adminShipments} param="status" current={status} extra={searchEntries(filters)}
        options={[{ value: "", label: "All", count: Object.values(counts).reduce((a, b) => a + b, 0) },
          ...Object.entries(shipmentStatusLabels).map(([value, label]) => ({ value, label, count: counts[value] ?? 0 }))]} />
      <p className="mt-5 text-sm text-muted" aria-live="polite">{data.total.toLocaleString("en")} shipment{data.total === 1 ? "" : "s"}{filtered ? " match this search" : ""}.</p>
      <div className="mt-3">
        <SimpleTable rows={data.items} caption={`Shipments, ${data.total} ${filtered ? "matching this search" : "in total"}`} empty={filtered ? "No shipments match this search." : "No shipments in this view."}
          columns={[
            { header: "Shipment", cell: (s) => <RowLink href={`${authRoutes.adminShipments}/${s.id}`} sub={`Order ${s.order}`}>{s.reference}</RowLink> },
            { header: "Buyer", cell: (s) => s.buyer },
            { header: "Destination", cell: (s) => [s.destination.location, s.destination.country].filter(Boolean).join(", ") },
            { header: "Carrier", cell: (s) => <>{s.carrier ?? "—"}<span className="block text-xs text-muted">{s.tracking_reference}</span></> },
            { header: "ETA", cell: (s) => formatDate(s.eta) },
            { header: "Status", cell: (s) => <StatusPill label={shipmentStatusLabels[s.status]} tone={shipmentTone(s.status)} /> },
          ]} />
      </div>
      <Pager page={page} pages={Math.max(1, Math.ceil(data.total / data.page_size))} href={(p) => `${authRoutes.adminShipments}?${searchQuery(filters, { status, page: p })}`} />
    </AdminFrame>
  );
}
