import type { Metadata } from "next";
import { Suspense } from "react";

import { Panel } from "@/components/account/PortalHeader";
import { ApiForm } from "@/components/admin/ApiForm";
import { AdminFrame, FilterChips, Pager, Stat, pageOf, pick } from "@/components/admin/Kit";
import { DocumentTable } from "@/components/compliance/Parts";
import { PageSkeleton } from "@/components/layout/PageSkeleton";
import { Notice } from "@/components/ui/Notice";
import { authRoutes } from "@/lib/auth/options";
import { backendGet, requireUser } from "@/lib/auth/server";
import { docTypeOptions, documentStateLabels, documentStatusLabels, ownerLabels, type ControlledDocument } from "@/lib/compliance/labels";

export const metadata: Metadata = { title: "Document register", robots: { index: false, follow: false } };
export const instant = false;

type Register = {
  items: ControlledDocument[]; total: number; page: number; pages: number; counts: Record<string, number>;
  owner_types: string[]; can_upload: string[]; document_types: Record<string, string[]>;
};

/** Records whose documents can be shared with that buyer company (backend BUYER_LINKED_OWNERS). */
const BUYER_LINKED = ["buyer", "order", "shipment", "payment"];
const STATES = ["verified", "pending", "expiring", "expired", "rejected"];

export default function DocumentsPage({ searchParams }: PageProps<"/admin/documents">) {
  return (
    <Suspense fallback={<PageSkeleton label="Loading the document register…" />}>
      <DocumentsView searchParams={searchParams} />
    </Suspense>
  );
}

async function DocumentsView({ searchParams }: { searchParams: PageProps<"/admin/documents">["searchParams"] }) {
  const sp = await searchParams;
  const me = await requireUser({ next: authRoutes.adminDocuments, staff: true, module: "documents" });
  const ownerType = pick(sp.owner_type);
  const ownerId = /^[0-9a-f]{24}$/.test(pick(sp.owner_id)) ? pick(sp.owner_id) : "";
  const documentType = /^[a-z_]+$/.test(pick(sp.document_type)) ? pick(sp.document_type) : "";
  const state = STATES.includes(pick(sp.state)) ? pick(sp.state) : "";
  const status = ["superseded", "withdrawn", "all"].includes(pick(sp.status)) ? pick(sp.status) : "active";
  const q = pick(sp.q);
  const page = pageOf(sp.page);

  const query = new URLSearchParams({ page: String(page), page_size: "25", status });
  for (const [k, v] of Object.entries({ owner_type: ownerType, owner_id: ownerId, state, q })) if (v) query.set(k, v);
  const data = await backendGet<Register>(`/api/admin/documents?${query}`).catch(() => null);
  if (!data) {
    return (
      <AdminFrame me={me} section="documents" eyebrow="Document control" title="Document register">
        <Notice tone="caution">Your role does not include access to controlled documents.</Notice>
      </AdminFrame>
    );
  }
  const canUpload = ownerType && data.can_upload.includes(ownerType);
  const owners = canUpload
    ? (await backendGet<{ items: { id: string; label: string | null }[] }>(`/api/admin/documents/owners?owner_type=${ownerType}`).catch(() => null))?.items ?? []
    : [];
  const types = ownerType ? data.document_types[ownerType] ?? [] : [];
  const keep = { owner_type: ownerType, owner_id: ownerId, q };
  const href = (p: number) => `${authRoutes.adminDocuments}?${new URLSearchParams(Object.fromEntries(Object.entries({ ...keep, state, status: status === "active" ? "" : status, page: String(p) }).filter(([, v]) => v)))}`;
  const ownerLabel = ownerId ? (owners.find((o) => o.id === ownerId)?.label ?? data.items[0]?.owner.label) : null;

  return (
    <AdminFrame me={me} section="documents" eyebrow="Document control" title="Document register">
      <div className="space-y-6">
        <Notice tone="info">
          Files are stored privately. They open only through this site after a permission check, and every download is logged. A new upload of the
          same document becomes a new version; earlier versions stay on record until their retention date. A document counts for compliance only once
          someone other than the uploader has verified it, and only until it expires.
        </Notice>

        <div className="grid grid-cols-2 gap-3 sm:grid-cols-5">
          {STATES.map((s) => (
            <Stat key={s} label={documentStateLabels[s]} value={data.counts[s] ?? 0} tone={(s === "expired" || s === "rejected") && data.counts[s] ? "warn" : undefined}
              href={`${authRoutes.adminDocuments}?${new URLSearchParams(Object.fromEntries(Object.entries({ owner_type: ownerType, state: s }).filter(([, v]) => v)))}`} />
          ))}
        </div>

        <div className="space-y-3">
          <FilterChips base={authRoutes.adminDocuments} param="owner_type" current={ownerType} extra={{ q }}
            options={[{ value: "", label: "All records" }, ...data.owner_types.map((o) => ({ value: o, label: ownerLabels[o] ?? o }))]} />
          <FilterChips base={authRoutes.adminDocuments} param="state" current={state} extra={{ ...keep, status: status === "active" ? "" : status }}
            options={[{ value: "", label: "Any state" }, ...STATES.map((s) => ({ value: s, label: documentStateLabels[s] }))]} />
          <FilterChips base={authRoutes.adminDocuments} param="status" current={status === "active" ? "" : status} extra={{ ...keep, state }}
            options={[{ value: "", label: documentStatusLabels.active }, ...["superseded", "withdrawn", "all"].map((s) => ({ value: s, label: documentStatusLabels[s] }))]} />
          <form action={authRoutes.adminDocuments} className="flex max-w-md gap-2">
            {ownerType ? <input type="hidden" name="owner_type" value={ownerType} /> : null}
            {ownerId ? <input type="hidden" name="owner_id" value={ownerId} /> : null}
            <label htmlFor="documents-q" className="sr-only">Search documents</label>
            <input id="documents-q" name="q" defaultValue={q} placeholder="Title, reference or file name" maxLength={100}
              className="h-10 min-w-0 flex-1 rounded-xl border border-line bg-white px-3 text-sm text-ink" />
            <button type="submit" className="h-10 rounded-xl bg-brand-800 px-4 text-sm font-semibold text-white hover:bg-brand-900">Search</button>
          </form>
          {ownerId ? <p className="text-sm text-muted">Showing documents of {ownerLabels[ownerType]?.toLowerCase()} {ownerLabel ?? ""}.</p> : null}
        </div>

        <DocumentTable rows={data.items} empty="No documents match." />
        <Pager page={data.page} pages={data.pages} href={href} />

        <Panel title="Upload a document" id="upload"
          description={canUpload ? "This adds a new document. To replace a document that is already on file (a renewal, for example), open it and upload a new version there." : undefined}>
          {canUpload ? (
            <ApiForm endpoint="/api/admin/documents" multipart="payload" fileKey="document" extra={{ owner_type: ownerType }} submitLabel="Upload" success="Uploaded. It now needs verification by a colleague."
              fields={[
                { name: "owner_id", label: ownerLabels[ownerType] ?? "Record", type: "select", options: owners.map((o) => ({ value: o.id, label: o.label ?? o.id })), defaultValue: ownerId },
                { name: "document_type", label: "Document type", type: "select", options: docTypeOptions(types), defaultValue: types.includes(documentType) ? documentType : "" },
                { name: "title", label: "Title", wide: true },
                { name: "reference_number", label: "Reference or certificate number", optional: true },
                { name: "issued_by", label: "Issued by", optional: true },
                { name: "issue_date", label: "Issue date", type: "date", optional: true },
                { name: "expiry_date", label: "Expiry date", type: "date", optional: true },
                ...(BUYER_LINKED.includes(ownerType) ? [{ name: "buyer_visible", label: "Share with the buyer company in its portal", type: "checkbox" as const, wide: true }] : []),
                { name: "document", label: "File", type: "file" },
              ]} />
          ) : (
            <p className="text-sm text-muted">
              {data.can_upload.length
                ? `Choose the kind of record first: ${data.can_upload.map((o) => ownerLabels[o]?.toLowerCase() ?? o).join(", ")}.`
                : "Your role can view these documents but not add them."}
            </p>
          )}
        </Panel>
      </div>
    </AdminFrame>
  );
}
