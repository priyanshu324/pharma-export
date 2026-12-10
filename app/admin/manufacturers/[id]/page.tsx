import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { Suspense } from "react";

import { DetailList, Panel } from "@/components/account/PortalHeader";
import { ApiForm } from "@/components/admin/ApiForm";
import { AdminFrame, RowLink, SimpleTable } from "@/components/admin/Kit";
import { ArchiveDialog } from "@/components/admin/Manage";
import { PageSkeleton } from "@/components/layout/PageSkeleton";
import { DocumentList, StatusPill, Timeline } from "@/components/rfq/Display";
import { can } from "@/lib/auth/capabilities";
import { authRoutes } from "@/lib/auth/options";
import { BackendError, backendGet, requireUser } from "@/lib/auth/server";
import { manufacturerDocTypes, manufacturerFields, type ManufacturerValues } from "@/lib/ops/forms";
import { batchStatusLabels, manufacturerDocLabels, opts, qualityLabels, verificationLabels } from "@/lib/ops/labels";
import { formatDate, numberFormat } from "@/lib/portal/labels";
import type { RfqDocument } from "@/lib/rfq/types";

export const metadata: Metadata = { title: "Manufacturer", robots: { index: false, follow: false } };
export const instant = false;

type Manufacturer = ManufacturerValues & {
  id: string; name: string; country: string; status: string; is_demo: boolean; can_manage: boolean; can_verify: boolean; archived_at: string | null;
  permissions: { type: string; number: string; issued_by: string | null; valid_until: string | null; scope: string | null; expired: boolean }[];
  verification: { status: string; note: string | null; at: string | null };
  products: { id: string; name: string; status: string }[]; documents: RfqDocument[];
  supply_history: { batch_id: string; batch_number: string; product: string | null; received_quantity: number | null; received_at: string | null; quality_status: string | null; status: string }[];
  events: { action: string; at: string; note: string | null }[];
};

export default function ManufacturerPage({ params }: PageProps<"/admin/manufacturers/[id]">) {
  return (
    <Suspense fallback={<PageSkeleton label="Loading the manufacturer…" />}>
      <ManufacturerView params={params} />
    </Suspense>
  );
}

async function ManufacturerView({ params }: { params: PageProps<"/admin/manufacturers/[id]">["params"] }) {
  const { id } = await params;
  const me = await requireUser({ next: `${authRoutes.adminManufacturers}/${id}`, staff: true, module: "manufacturers" });
  let m: Manufacturer;
  try {
    const data = await backendGet<{ manufacturer: Manufacturer }>(`/api/admin/manufacturers/${encodeURIComponent(id)}`);
    if (!data) notFound();
    m = data.manufacturer;
  } catch (error) {
    if (error instanceof BackendError && error.status === 404) notFound();
    throw error;
  }
  const archived = m.status === "archived";
  const editable = can(me, "manufacturers", "edit") && !archived;
  return (
    <AdminFrame me={me} section="manufacturers" eyebrow="Manufacturer" title={m.name}
      header={<div className="mt-4 flex flex-wrap gap-2"><StatusPill label={verificationLabels[m.verification.status]} tone={m.verification.status === "verified" ? "success" : "action"} />
        {archived ? <StatusPill label="Archived" tone="muted" /> : null}</div>}>
      <div className="grid gap-6 lg:grid-cols-12">
        <div className="min-w-0 space-y-6 lg:col-span-8">
          <Panel title="Licences and permissions" id="permissions" description="As recorded by staff from the manufacturer's documents.">
            <SimpleTable rows={m.permissions} minWidth={520} caption="Licences and permissions" empty="None recorded."
              columns={[
                { header: "Type", cell: (x) => manufacturerDocLabels[x.type] ?? x.type },
                { header: "Number", cell: (x) => <>{x.number}<span className="block text-xs text-muted">{x.issued_by}</span></> },
                { header: "Valid until", cell: (x) => <span className={x.expired ? "font-semibold text-red-800" : ""}>{formatDate(x.valid_until)}{x.expired ? " (expired)" : ""}</span> },
                { header: "Scope", cell: (x) => x.scope ?? "—" },
              ]} />
            {editable ? (
              <details className="mt-4 rounded-2xl border border-line p-4">
                <summary className="cursor-pointer text-sm font-semibold text-brand-900">Record a licence or permission</summary>
                <div className="mt-4">
                  <ApiForm endpoint={`/api/admin/manufacturers/${m.id}/permissions`} submitLabel="Record" success="Recorded."
                    fields={[{ name: "type", label: "Type", type: "select", options: opts(manufacturerDocLabels) }, { name: "number", label: "Number" },
                      { name: "issued_by", label: "Issued by", optional: true }, { name: "valid_until", label: "Valid until", type: "date", optional: true },
                      { name: "scope", label: "Scope", type: "textarea", optional: true, wide: true }]} />
                </div>
              </details>
            ) : null}
          </Panel>
          <Panel title="Supply history" id="history" description="Batches received from this manufacturer and their quality outcome.">
            <SimpleTable rows={m.supply_history} minWidth={620} caption="Batches received" empty="No batches received yet."
              columns={[
                { header: "Batch", cell: (b) => <RowLink href={`${authRoutes.adminInventory}/${b.batch_id}`} sub={b.product}>{b.batch_number}</RowLink> },
                { header: "Received", cell: (b) => <>{numberFormat.format(b.received_quantity ?? 0)}<span className="block text-xs text-muted">{formatDate(b.received_at)}</span></> },
                { header: "Quality", cell: (b) => qualityLabels[b.quality_status ?? ""] ?? "—" },
                { header: "Status", cell: (b) => batchStatusLabels[b.status] },
              ]} />
          </Panel>
          {editable ? (
            <Panel title="Edit profile" id="edit">
              <ApiForm key={m.verification.at ?? m.name} endpoint={`/api/admin/manufacturers/${m.id}`} method="PUT" submitLabel="Save profile" success="Saved."
                extra={{ permissions: m.permissions.map((x) => ({ type: x.type, number: x.number, issued_by: x.issued_by, valid_until: x.valid_until, scope: x.scope })) }}
                fields={manufacturerFields(m)} />
            </Panel>
          ) : null}
        </div>
        <aside className="min-w-0 space-y-6 lg:col-span-4">
          <Panel title="Profile" id="profile">
            <DetailList rows={[["Legal name", m.legal_name], ["Country", m.country], ["Shown to buyers", m.disclosure === "buyers" ? "Yes" : "On request"],
              ["Contact", [m.contact?.name, m.contact?.email, m.contact?.phone].filter(Boolean).join(" · ")], ["Address", m.contact?.address], ["Website", m.contact?.website],
              ["Verification note", m.verification.note], ["Products", m.products.map((p) => p.name).join(", ")]]} />
          </Panel>
          <Panel title="Documents" id="documents">
            <DocumentList documents={m.documents} hrefBase={`/api/admin/manufacturers/${m.id}/documents`} />
            {editable ? (
              <div className="mt-4">
                <ApiForm endpoint={`/api/admin/manufacturers/${m.id}/documents`} multipart="files" submitLabel="Upload" success="Uploaded."
                  fields={[{ name: "document", label: "Document", type: "file", docTypes: manufacturerDocTypes }]} />
              </div>
            ) : null}
          </Panel>
          {can(me, "manufacturers", "approve") && !archived ? (
            <Panel title="Verification" id="verify" description="A compliance decision. Verifying needs at least one recorded licence and its uploaded document.">
              <ApiForm endpoint={`/api/admin/manufacturers/${m.id}/verification`} submitLabel="Save verification" success="Verification updated."
                fields={[{ name: "status", label: "Status", type: "select", options: opts(verificationLabels) }, { name: "note", label: "Basis for the decision", type: "textarea", wide: true }]} />
            </Panel>
          ) : null}
          {can(me, "manufacturers", "archive") ? (
            <Panel title={archived ? "Restore" : "Archive"} id="archive">
              {archived ? (
                <ArchiveDialog restore endpoint={`/api/admin/manufacturers/${m.id}/restore`} label="Restore manufacturer" confirm="Restore this manufacturer?" />
              ) : (
                <ArchiveDialog endpoint={`/api/admin/manufacturers/${m.id}/archive`} label="Archive manufacturer"
                  confirm="Archive this manufacturer? It can no longer be chosen for products or batches; its history is kept."
                  description="Refused while products use it or its stock is still on hand. Nothing is deleted." />
              )}
            </Panel>
          ) : null}
          <Panel title="Activity" id="events"><Timeline entries={m.events.map((e) => ({ label: e.action, at: e.at, note: e.note }))} /></Panel>
        </aside>
      </div>
    </AdminFrame>
  );
}
