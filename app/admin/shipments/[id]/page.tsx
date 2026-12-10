import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { Suspense } from "react";

import { DetailList, Panel } from "@/components/account/PortalHeader";
import { ApiForm } from "@/components/admin/ApiForm";
import { AdminFrame, SimpleTable } from "@/components/admin/Kit";
import { DocState } from "@/components/compliance/Parts";
import { PageSkeleton } from "@/components/layout/PageSkeleton";
import { DocumentList, StatusPill, Timeline } from "@/components/rfq/Display";
import { Notice } from "@/components/ui/Notice";
import { can } from "@/lib/auth/capabilities";
import { authRoutes } from "@/lib/auth/options";
import { BackendError, backendGet, requireUser } from "@/lib/auth/server";
import { docTypeLabel, issuerLabels } from "@/lib/compliance/labels";
import { opts, shipmentStatusLabels, shipmentTone, shippingMethodLabels } from "@/lib/ops/labels";
import type { Shipment } from "@/lib/ops/types";
import { formatDate, numberFormat } from "@/lib/portal/labels";
import { rfqDocumentLabels, unitLabels } from "@/lib/rfq/labels";
import { formatMoney } from "@/lib/rfq/money";

export const metadata: Metadata = { title: "Shipment", robots: { index: false, follow: false } };
export const instant = false;

type ExportRow = {
  id: string; document_type: string; issuer_type: string; mandatory: boolean; source: "standard" | "country_rule"; rule_note: string | null;
  not_applicable: boolean; not_applicable_reason: string | null; state: string;
  document: { id: string; title: string; version: number; expiry_date: string | null } | null;
};
type Checklist = { items: ExportRow[]; problems: string[]; can_manage: boolean; can_upload: boolean };

const SHIPMENT_DOCS = ["commercial_invoice", "packing_list", "certificate_of_analysis", "air_waybill", "bill_of_lading", "certificate_of_origin", "insurance_certificate", "other"];

export default function AdminShipmentPage({ params }: PageProps<"/admin/shipments/[id]">) {
  return (
    <Suspense fallback={<PageSkeleton label="Loading the shipment…" />}>
      <ShipmentView params={params} />
    </Suspense>
  );
}

async function ShipmentView({ params }: { params: PageProps<"/admin/shipments/[id]">["params"] }) {
  const { id } = await params;
  const me = await requireUser({ next: `${authRoutes.adminShipments}/${id}`, staff: true, module: "shipments" });
  let s: Shipment;
  try {
    const data = await backendGet<{ shipment: Shipment }>(`/api/admin/shipments/${encodeURIComponent(id)}`);
    if (!data) notFound();
    s = data.shipment;
  } catch (error) {
    if (error instanceof BackendError && error.status === 404) notFound();
    throw error;
  }
  const checklist = await backendGet<Checklist>(`/api/admin/compliance/shipments/${s.id}/export-documents`).catch(() => null);
  const next = s.next_statuses ?? [];
  const pay = s.payment;
  return (
    <AdminFrame me={me} section="shipments" eyebrow="Shipment" title={s.reference}
      header={<div className="mt-4 flex flex-wrap items-center gap-3 text-sm"><StatusPill label={shipmentStatusLabels[s.status]} tone={shipmentTone(s.status)} /><Link href={`${authRoutes.adminOrders}/${s.order.id}`} className="font-semibold text-brand-800 hover:underline">{s.order.reference}</Link></div>}>
      <div className="grid gap-6 lg:grid-cols-12">
        <div className="min-w-0 space-y-6 lg:col-span-8">
          {next.length ? (
            <Panel title="Update status" id="status">
              {s.missing_documents?.length ? <Notice tone="caution" className="mb-4">Before it can be ready for dispatch: add the {s.missing_documents.map((d) => rfqDocumentLabels[d]?.toLowerCase() ?? d).join(" and ")}.</Notice> : null}
              {pay && !pay.prepayment_met ? <Notice tone="caution" className="mb-4">Dispatch needs verified payments of {formatMoney(pay.prepayment_required, "USD")}; verified so far {formatMoney(pay.verified, "USD")}.</Notice> : null}
              <ApiForm endpoint={`/api/admin/shipments/${s.id}/status`} submitLabel="Update status" success="Status updated." idempotent
                fields={[
                  { name: "status", label: "New status", type: "select", options: next.map((v) => ({ value: v, label: shipmentStatusLabels[v] })) },
                  { name: "location", label: "Location", optional: true },
                  { name: "dispatch_date", label: "Dispatch date (when dispatching)", type: "date", optional: true },
                  { name: "eta", label: "Estimated arrival", type: "date", optional: true },
                  { name: "note", label: "Note (required when delayed or cancelled)", type: "textarea", optional: true, wide: true },
                ]} />
            </Panel>
          ) : null}
          <Panel title="Contents" id="contents">
            <SimpleTable rows={s.lines} minWidth={480} caption="Reserved batches in this shipment" empty="No lines."
              columns={[
                { header: "Product", cell: (l) => `${l.product.name} ${l.product.strength}` },
                { header: "Batch", cell: (l) => <>{l.batch_number}<span className="block text-xs text-muted">Expires {formatDate(l.expiry_date)}</span></> },
                { header: "Quantity", align: "right", cell: (l) => `${numberFormat.format(l.quantity)} ${unitLabels[l.unit] ?? l.unit}` },
              ]} />
          </Panel>
          <Panel title="Shipping documents" id="documents">
            <DocumentList documents={s.documents} hrefBase={`/api/admin/shipments/${s.id}/documents`} />
            {s.can_edit ? (
              <div className="mt-5 border-t border-line pt-5">
                <ApiForm endpoint={`/api/admin/shipments/${s.id}/documents`} multipart="files" submitLabel="Upload document" success="Document uploaded."
                  fields={[{ name: "document", label: "Document", type: "file", docTypes: SHIPMENT_DOCS.map((d) => ({ value: d, label: rfqDocumentLabels[d] ?? d })) }]} />
              </div>
            ) : null}
          </Panel>
          {checklist ? (
            <Panel title="Export documents" id="export-documents"
              description="What this shipment needs. Each document is uploaded and verified as a controlled document of the shipment; the system records and checks documents but never generates certificates.">
              {checklist.problems.length ? (
                <Notice tone="caution" className="mb-4" title="Ready for dispatch and dispatch are blocked until:">
                  <ul className="mt-1 list-disc space-y-1 pl-5">{checklist.problems.map((x) => <li key={x}>{x}</li>)}</ul>
                </Notice>
              ) : null}
              <SimpleTable rows={checklist.items} minWidth={680} caption="Export document checklist" empty="No export documents listed."
                columns={[
                  { header: "Document", cell: (r) => <>{docTypeLabel(r.document_type)}<span className="block text-xs text-muted">{issuerLabels[r.issuer_type] ?? r.issuer_type}{r.rule_note ? ` · ${r.rule_note}` : ""}</span></> },
                  { header: "Needed", cell: (r) => <>{r.mandatory ? "Mandatory" : "If applicable"}<span className="block text-xs text-muted">{r.source === "country_rule" ? "Destination rules" : "Standard set"}</span></> },
                  { header: "State", cell: (r) => (
                    <>
                      <DocState state={r.state} />
                      {r.document ? <Link href={`${authRoutes.adminDocuments}/${r.document.id}`} className="mt-1 block text-xs text-brand-800 hover:underline">{r.document.title} (v{r.document.version})</Link> : null}
                      {r.not_applicable && r.not_applicable_reason ? <span className="mt-1 block text-xs text-muted">{r.not_applicable_reason}</span> : null}
                    </>
                  ) },
                  { header: "", cell: (r) => (
                    <div className="space-y-2 text-sm">
                      {!r.document && !r.not_applicable && checklist.can_upload ? (
                        <Link href={`${authRoutes.adminDocuments}?owner_type=shipment&owner_id=${s.id}&document_type=${r.document_type}#upload`} className="font-semibold text-brand-800 hover:underline">Upload</Link>
                      ) : null}
                      {!r.mandatory && can(me, "shipments", "manage") ? (
                        <details>
                          <summary className="cursor-pointer text-xs font-semibold text-brand-800">{r.not_applicable ? "Mark as needed" : "Not needed?"}</summary>
                          <div className="mt-3 min-w-64">
                            <ApiForm endpoint={`/api/admin/compliance/export-documents/${r.id}`} extra={{ not_applicable: !r.not_applicable }} submitLabel="Save" success="Saved."
                              fields={r.not_applicable ? [] : [{ name: "reason", label: "Why this document is not needed", type: "textarea", wide: true }]} />
                          </div>
                        </details>
                      ) : null}
                    </div>
                  ) },
                ]} />
            </Panel>
          ) : null}
        </div>
        <aside className="min-w-0 space-y-6 lg:col-span-4">
          <Panel title="Details" id="details">
            <DetailList rows={[
              ["Destination", [s.destination.location, s.destination.country].filter(Boolean).join(", ")],
              ["Method", s.shipping_method ? shippingMethodLabels[s.shipping_method] : null], ["Carrier", s.carrier], ["Tracking", s.tracking_reference],
              ["Dispatched", formatDate(s.dispatch_date)], ["ETA", formatDate(s.eta)], ["Delay", s.delay_reason],
            ]} />
            {s.can_edit ? (
              <div className="mt-5 border-t border-line pt-5">
                <ApiForm endpoint={`/api/admin/shipments/${s.id}`} method="PATCH" extra={{ version: s.version }} submitLabel="Save details" success="Saved."
                  fields={[
                    { name: "shipping_method", label: "Method", type: "select", optional: true, options: opts(shippingMethodLabels), defaultValue: s.shipping_method ?? "" },
                    { name: "carrier", label: "Carrier", optional: true, defaultValue: s.carrier ?? "" },
                    { name: "tracking_reference", label: "Tracking reference", optional: true, defaultValue: s.tracking_reference ?? "" },
                    { name: "eta", label: "Estimated arrival", type: "date", optional: true, defaultValue: s.eta ?? "" },
                  ]} />
              </div>
            ) : null}
          </Panel>
          <Panel title="Events" id="events">
            <Timeline entries={s.events.map((e) => ({ label: shipmentStatusLabels[e.status], at: e.at, note: [e.location, e.note].filter(Boolean).join(" · ") || null, actor: e.actor }))} />
          </Panel>
        </aside>
      </div>
    </AdminFrame>
  );
}
