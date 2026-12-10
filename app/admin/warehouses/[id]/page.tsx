import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { Suspense } from "react";

import { DetailList, Panel } from "@/components/account/PortalHeader";
import { ApiForm } from "@/components/admin/ApiForm";
import { AdminFrame, SimpleTable } from "@/components/admin/Kit";
import { AccessDenied, ArchiveDialog } from "@/components/admin/Manage";
import { PageSkeleton } from "@/components/layout/PageSkeleton";
import { StatusPill, Timeline } from "@/components/rfq/Display";
import { can } from "@/lib/auth/capabilities";
import { authRoutes } from "@/lib/auth/options";
import { BackendError, backendGet, requireUser } from "@/lib/auth/server";
import { locationTypeLabels, opts } from "@/lib/ops/labels";
import type { Warehouse } from "@/lib/ops/types";
import { numberFormat } from "@/lib/portal/labels";

export const metadata: Metadata = { title: "Warehouse", robots: { index: false, follow: false } };
export const instant = false;

type Detail = Warehouse & { can_manage: boolean; events: { action: string; at: string; note: string | null }[] };

export default function WarehousePage({ params }: PageProps<"/admin/warehouses/[id]">) {
  return (
    <Suspense fallback={<PageSkeleton label="Loading the warehouse…" />}>
      <WarehouseView params={params} />
    </Suspense>
  );
}

async function WarehouseView({ params }: { params: PageProps<"/admin/warehouses/[id]">["params"] }) {
  const { id } = await params;
  const me = await requireUser({ next: `${authRoutes.adminWarehouses}/${id}`, staff: true, module: "warehouses" });
  let w: Detail;
  try {
    const data = await backendGet<{ warehouse: Detail }>(`/api/admin/warehouses/${encodeURIComponent(id)}`);
    if (!data) notFound();
    w = data.warehouse;
  } catch (error) {
    if (error instanceof BackendError && error.status === 404) notFound();
    if (error instanceof BackendError && error.status === 403) {
      return (
        <AdminFrame me={me} section="warehouses" title="Warehouse">
          <AccessDenied what="warehouses" backHref={authRoutes.adminDashboard} backLabel="Back to the dashboard" />
        </AdminFrame>
      );
    }
    throw error;
  }
  const onHand = w.locations.reduce((sum, l) => sum + l.on_hand, 0);
  const active = w.status === "active";
  return (
    <AdminFrame me={me} section="warehouses" eyebrow="Warehouse" title={`${w.code} · ${w.name}`}
      header={<div className="mt-4"><StatusPill label={active ? "Active" : "Inactive"} tone={active ? "success" : "muted"} /></div>}>
      <div className="grid gap-6 lg:grid-cols-12">
        <div className="min-w-0 space-y-6 lg:col-span-8">
          <Panel title="Storage locations" id="locations" description="Stock figures come from the batches stored in each location.">
            <SimpleTable rows={w.locations} minWidth={560} caption={`Locations in ${w.name}`} empty="No locations yet."
              columns={[
                { header: "Location", cell: (l) => <>{l.code}<span className="block text-xs text-muted">{l.description}</span></> },
                { header: "Type", cell: (l) => <>{locationTypeLabels[l.type]}<span className="block text-xs text-muted">{l.temperature_range}</span></> },
                { header: "On hand", align: "right", cell: (l) => numberFormat.format(l.on_hand) },
                { header: "Reserved", align: "right", cell: (l) => numberFormat.format(l.reserved) },
                { header: "Status", cell: (l) => <StatusPill label={l.status === "active" ? "Active" : "Inactive"} tone={l.status === "active" ? "success" : "muted"} /> },
              ]} />
            {can(me, "warehouses", "edit") ? (
              <div className="mt-4 space-y-3">
                {w.locations.map((l) => (
                  <details key={`${l.id}-${l.status}-${l.type}`} className="rounded-2xl border border-line p-4">
                    <summary className="cursor-pointer text-sm font-semibold text-brand-900">Edit location {l.code}</summary>
                    <p className="mt-2 text-xs text-muted">A location that still holds stock cannot change type or be deactivated.</p>
                    <div className="mt-4">
                      <ApiForm endpoint={`/api/admin/locations/${l.id}`} method="PUT" submitLabel="Save location" success="Location saved."
                        fields={[{ name: "code", label: "Code", defaultValue: l.code }, { name: "type", label: "Type", type: "select", options: opts(locationTypeLabels), defaultValue: l.type },
                          { name: "temperature_range", label: "Temperature range", optional: true, defaultValue: l.temperature_range ?? "" },
                          { name: "description", label: "Description", optional: true, defaultValue: l.description ?? "" },
                          { name: "status", label: "Status", type: "select", options: [{ value: "active", label: "Active" }, { value: "inactive", label: "Inactive" }], defaultValue: l.status }]} />
                    </div>
                  </details>
                ))}
                {active ? (
                  <details className="rounded-2xl border border-line p-4">
                    <summary className="cursor-pointer text-sm font-semibold text-brand-900">Add a location</summary>
                    <div className="mt-4">
                      <ApiForm endpoint={`/api/admin/warehouses/${w.id}/locations`} submitLabel="Add location" success="Location added."
                        fields={[{ name: "code", label: "Code", placeholder: "A-03" }, { name: "type", label: "Type", type: "select", options: opts(locationTypeLabels) },
                          { name: "temperature_range", label: "Temperature range", optional: true }, { name: "description", label: "Description", optional: true }]} />
                    </div>
                  </details>
                ) : null}
              </div>
            ) : null}
          </Panel>
          {can(me, "warehouses", "edit") ? (
            <Panel title="Edit warehouse" id="edit">
              <ApiForm key={`${w.code}-${w.name}-${w.status}`} endpoint={`/api/admin/warehouses/${w.id}`} method="PUT" submitLabel="Save warehouse" success="Saved."
                extra={{ status: w.status }}
                fields={[{ name: "code", label: "Code", defaultValue: w.code }, { name: "name", label: "Name", defaultValue: w.name },
                  { name: "country", label: "Country", defaultValue: w.country }, { name: "licence_reference", label: "Licence reference", optional: true, defaultValue: w.licence_reference ?? "" },
                  { name: "address", label: "Address", type: "textarea", optional: true, wide: true, defaultValue: w.address ?? "" }]} />
            </Panel>
          ) : null}
        </div>
        <aside className="min-w-0 space-y-6 lg:col-span-4">
          <Panel title="Profile" id="profile">
            <DetailList rows={[["Code", w.code], ["Country", w.country], ["Address", w.address], ["Licence reference", w.licence_reference],
              ["Locations", String(w.locations.length)], ["Units on hand", numberFormat.format(onHand)], ["Demonstration data", w.is_demo ? "Yes" : null]]} />
          </Panel>
          {can(me, "warehouses", "archive") ? (
            <Panel title={active ? "Deactivate" : "Reactivate"} id="status">
              {active ? (
                <ArchiveDialog endpoint={`/api/admin/warehouses/${w.id}/deactivate`} label="Deactivate warehouse"
                  confirm="Deactivate this warehouse? No stock can be received or moved into it until it is reactivated."
                  description={onHand > 0 ? `It still holds ${numberFormat.format(onHand)} units, so it cannot be deactivated until that stock is transferred or written off.` : "Stops new receipts and transfers into it. Its history is kept."} />
              ) : (
                <ArchiveDialog restore endpoint={`/api/admin/warehouses/${w.id}/reactivate`} label="Reactivate warehouse" confirm="Reactivate this warehouse?" />
              )}
            </Panel>
          ) : null}
          <Panel title="Activity" id="events"><Timeline entries={w.events.map((e) => ({ label: e.action, at: e.at, note: e.note }))} /></Panel>
        </aside>
      </div>
    </AdminFrame>
  );
}
