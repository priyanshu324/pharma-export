import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { Suspense } from "react";

import { DetailList, Panel } from "@/components/account/PortalHeader";
import { ApiForm } from "@/components/admin/ApiForm";
import { AdminFrame, SimpleTable } from "@/components/admin/Kit";
import { PageSkeleton } from "@/components/layout/PageSkeleton";
import { BatchCorrectionsPanel, type BatchCorrectionList } from "@/components/ops/BatchCorrections";
import { StatusPill, Timeline } from "@/components/rfq/Display";
import { Notice } from "@/components/ui/Notice";
import { authRoutes } from "@/lib/auth/options";
import { BackendError, backendGet, requireUser } from "@/lib/auth/server";
import { adjustmentReasonLabels, batchStatusLabels, batchTone, movementLabels, opts, qualityLabels } from "@/lib/ops/labels";
import type { BatchDetail, Warehouse } from "@/lib/ops/types";
import { formatDate, formatDateTime, numberFormat } from "@/lib/portal/labels";

export const metadata: Metadata = { title: "Batch", robots: { index: false, follow: false } };
export const instant = false;

export default function BatchPage({ params }: PageProps<"/admin/inventory/[id]">) {
  return (
    <Suspense fallback={<PageSkeleton label="Loading the batch…" />}>
      <BatchView params={params} />
    </Suspense>
  );
}

function Action({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <details className="rounded-2xl border border-line p-4">
      <summary className="cursor-pointer font-semibold text-brand-900">{title}</summary>
      <div className="mt-4">{children}</div>
    </details>
  );
}

async function BatchView({ params }: { params: PageProps<"/admin/inventory/[id]">["params"] }) {
  const { id } = await params;
  const me = await requireUser({ next: `${authRoutes.adminInventory}/${id}`, staff: true, module: "inventory" });
  let b: BatchDetail;
  try {
    const data = await backendGet<{ batch: BatchDetail }>(`/api/admin/batches/${encodeURIComponent(id)}`);
    if (!data) notFound();
    b = data.batch;
  } catch (error) {
    if (error instanceof BackendError && error.status === 404) notFound();
    throw error;
  }
  const can = (a: string) => b.allowed_actions.includes(a);
  const warehouses = can("receive") || can("adjust") ? await backendGet<{ items: Warehouse[] }>("/api/admin/warehouses") : null;
  const allLocations = (warehouses?.items ?? []).flatMap((w) =>
    w.locations.filter((l) => l.status === "active").map((l) => ({ value: l.id, label: `${w.code} / ${l.code} (${l.type})`, type: l.type })));
  const held = b.stock.filter((s) => s.on_hand > 0).map((s) => ({ value: s.location_id, label: `${s.location} (${s.available} free)` }));
  const allocatable = allLocations.filter((l) => !["quarantine", "dispatch"].includes(l.type));
  const unit = b.unit;
  const corrections = await backendGet<BatchCorrectionList>(`/api/admin/batches/${encodeURIComponent(b.id)}/corrections`);
  return (
    <AdminFrame me={me} section="inventory" eyebrow={`${b.product.name} ${b.product.strength}`} title={`Batch ${b.batch_number}`}
      header={<div className="mt-4 flex flex-wrap items-center gap-3 text-sm"><StatusPill label={batchStatusLabels[b.status]} tone={batchTone(b.status)} /><span className="text-muted">{qualityLabels[b.quality_status ?? ""] ?? ""} · expires {formatDate(b.expiry_date)}</span></div>}>
      {b.discrepancies.length ? <Notice tone="caution" title="Stock discrepancy" className="mb-6">{b.discrepancies.flat().join("; ")}</Notice> : null}
      {b.is_demo ? <Notice tone="demo" className="mb-6">Demonstration batch: placeholder data for testing.</Notice> : null}
      <div className="grid gap-6 lg:grid-cols-12">
        <div className="min-w-0 space-y-6 lg:col-span-8">
          <Panel title="Stock by location" id="stock">
            <SimpleTable rows={b.stock} minWidth={480} caption="On-hand, reserved and available stock per location" empty="No stock received yet."
              columns={[
                { header: "Location", cell: (s) => <>{s.location}<span className="block text-xs text-muted">{s.location_type}</span></> },
                { header: "On hand", align: "right", cell: (s) => numberFormat.format(s.on_hand) },
                { header: "Reserved", align: "right", cell: (s) => numberFormat.format(s.reserved) },
                { header: "Available", align: "right", cell: (s) => numberFormat.format(s.available) },
              ]} />
            <p className="mt-3 text-sm text-muted">
              Totals ({unit}): {numberFormat.format(b.on_hand ?? 0)} on hand, {numberFormat.format(b.reserved ?? 0)} reserved, {numberFormat.format(b.available)} available, {numberFormat.format(b.dispatched ?? 0)} dispatched.
            </p>
          </Panel>
          <Panel title="Ledger" id="ledger" description="Every quantity change, numbered. Nothing is ever overwritten.">
            <SimpleTable rows={b.movements} minWidth={720} caption="Stock movements for this batch" empty="No movements."
              columns={[
                { header: "#", cell: (m) => m.seq },
                { header: "Movement", cell: (m) => <>{movementLabels[m.type]}<span className="block text-xs text-muted">{[m.location, m.to_location && `to ${m.to_location}`].filter(Boolean).join(" ")}</span></> },
                { header: "Change", align: "right", cell: (m) => `${m.delta_on_hand > 0 ? "+" : ""}${m.delta_on_hand} / ${m.delta_reserved > 0 ? "+" : ""}${m.delta_reserved}` },
                { header: "Balance", align: "right", cell: (m) => `${m.balance_after.on_hand} · ${m.balance_after.reserved} · ${m.balance_after.available}` },
                { header: "Reference", cell: (m) => <>{m.reference?.label ?? "—"}{m.reason ? <span className="block text-xs text-muted">{adjustmentReasonLabels[m.reason]}</span> : null}{m.note ? <span className="block text-xs text-muted">{m.note}</span> : null}</> },
                { header: "By", cell: (m) => <>{m.actor ?? "System"}<span className="block text-xs text-muted">{formatDateTime(m.created_at)}</span></> },
              ]} />
            <p className="mt-2 text-xs text-muted">Change: on hand / reserved. Balance: on hand · reserved · available.</p>
          </Panel>
          {can("receive") || can("transfer") || can("adjust") || can("reserve") ? (
            <Panel title="Stock actions" id="actions">
              <div className="space-y-4">
                {can("receive") ? (
                  <Action title="Receive more stock">
                    <ApiForm endpoint={`/api/admin/batches/${b.id}/receive`} submitLabel="Record receipt" success="Receipt recorded."
                      fields={[{ name: "location_id", label: "Location", type: "select", options: allLocations }, { name: "quantity", label: `Quantity (${unit})`, type: "int" },
                        { name: "supplier_reference", label: "Supplier reference", optional: true }, { name: "note", label: "Note", type: "textarea", optional: true, wide: true }]} />
                  </Action>
                ) : null}
                {can("transfer") && held.length ? (
                  <Action title="Transfer between locations">
                    <ApiForm endpoint={`/api/admin/batches/${b.id}/transfer`} submitLabel="Transfer" success="Transfer recorded."
                      fields={[{ name: "from_location_id", label: "From", type: "select", options: held }, { name: "to_location_id", label: "To", type: "select", options: allLocations },
                        { name: "quantity", label: `Quantity (${unit})`, type: "int" }, { name: "note", label: "Note", type: "textarea", optional: true, wide: true }]} />
                  </Action>
                ) : null}
                {can("adjust") ? (
                  <Action title="Adjust quantity">
                    <ApiForm endpoint={`/api/admin/batches/${b.id}/adjust`} submitLabel="Record adjustment" success="Adjustment recorded."
                      fields={[{ name: "location_id", label: "Location", type: "select", options: allLocations }, { name: "delta", label: "Change (negative to remove)", type: "int" },
                        { name: "reason", label: "Reason", type: "select", options: opts(adjustmentReasonLabels) }, { name: "note", label: "Explanation", type: "textarea", wide: true }]} />
                  </Action>
                ) : null}
                {can("reserve") && b.status === "released" ? (
                  <Action title="Reserve stock (manual hold)">
                    <ApiForm endpoint={`/api/admin/batches/${b.id}/reservations`} submitLabel="Reserve" success="Reserved."
                      fields={[{ name: "location_id", label: "Location", type: "select", options: allocatable }, { name: "quantity", label: `Quantity (${unit})`, type: "int" },
                        { name: "reference", label: "Reason or reference" }, { name: "note", label: "Note", type: "textarea", optional: true, wide: true }]} />
                  </Action>
                ) : null}
              </div>
            </Panel>
          ) : null}
        </div>
        <aside className="min-w-0 space-y-6 lg:col-span-4">
          {can("quality") ? (
            <Panel title="Quality decision" id="quality">
              <ApiForm endpoint={`/api/admin/batches/${b.id}/quality`} submitLabel="Record decision" success="Quality decision recorded."
                fields={[{ name: "quality_status", label: "Decision", type: "select", options: [{ value: "approved", label: "Approved" }, { value: "rejected", label: "Rejected (blocks the batch)" }] },
                  { name: "note", label: "Basis for the decision", type: "textarea", wide: true }]} />
            </Panel>
          ) : null}
          {can("release") ? (
            <Panel title="Release status" id="release">
              <ApiForm endpoint={`/api/admin/batches/${b.id}/release`} submitLabel="Change status" success="Status changed."
                fields={[{ name: "status", label: "New status", type: "select", options: ["released", "blocked", "quarantine"].filter((s) => s !== b.status).map((s) => ({ value: s, label: batchStatusLabels[s] })) },
                  { name: "note", label: "Reason", type: "textarea", wide: true }]} />
            </Panel>
          ) : null}
          <Panel title="Batch details" id="details">
            <DetailList rows={[
              ["Product", <Link key="p" href={`${authRoutes.adminProducts}/${b.product.id}`} className="font-semibold text-brand-800 hover:underline">{b.product.name} {b.product.strength}</Link>],
              ["Manufacturer", b.manufacturer ? <Link key="m" href={`${authRoutes.adminManufacturers}/${b.manufacturer.id}`} className="font-semibold text-brand-800 hover:underline">{b.manufacturer.name}</Link> : null],
              ["Manufactured", formatDate(b.manufacturing_date)], ["Expiry", `${formatDate(b.expiry_date)} (${b.days_to_expiry} days)`],
              ["Received", `${numberFormat.format(b.received_quantity ?? 0)} ${unit}`], ["Supplier reference", b.supplier_reference],
              ["Storage", b.storage_conditions], ["Packaging", b.packaging], ["Markets", b.country_restrictions.length ? b.country_restrictions.join(", ") : "All eligible"],
              ["Quality note", b.quality_note],
            ]} />
          </Panel>
          {corrections ? (
            <BatchCorrectionsPanel batchId={b.id} data={corrections}
              eligible={b.status === "quarantine" && b.stock.every((s) => s.reserved === 0)} />
          ) : null}
          <Panel title="Active reservations" id="reservations">
            {b.reservations.length ? (
              <ul className="space-y-3 text-sm">
                {b.reservations.map((r) => (
                  <li key={r.id} className="flex items-start justify-between gap-3">
                    <span>
                      {numberFormat.format(r.quantity)} {unit} · {r.order ? <Link href={`${authRoutes.adminOrders}/${r.order.id}`} className="font-semibold text-brand-800 hover:underline">{r.order.reference}</Link> : r.reference}
                      <span className="block text-xs text-muted">{r.location}</span>
                    </span>
                    {r.purpose === "manual" && can("reserve") ? <ApiForm endpoint={`/api/admin/reservations/${r.id}/release`} fields={[]} submitLabel="Release" variant="secondary" success="Released." /> : null}
                  </li>
                ))}
              </ul>
            ) : <p className="text-sm text-muted">None.</p>}
          </Panel>
          <Panel title="Status history" id="events">
            <Timeline entries={b.events.map((e) => ({ label: e.action, at: e.at, actor: e.actor, note: e.note }))} />
          </Panel>
        </aside>
      </div>
    </AdminFrame>
  );
}
