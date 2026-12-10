import { Download } from "lucide-react";
import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { Suspense } from "react";

import { DetailList, Panel } from "@/components/account/PortalHeader";
import { ApiForm } from "@/components/admin/ApiForm";
import { AdminFrame } from "@/components/admin/Kit";
import { AuditHistory, DocState, DocumentTable, expiryText } from "@/components/compliance/Parts";
import { PageSkeleton } from "@/components/layout/PageSkeleton";
import { Notice } from "@/components/ui/Notice";
import { authRoutes } from "@/lib/auth/options";
import { BackendError, backendGet, requireUser } from "@/lib/auth/server";
import { docTypeLabel, fileSize, ownerLabels, type ControlledDocument, type HistoryEntry } from "@/lib/compliance/labels";
import { formatDate, formatDateTime } from "@/lib/portal/labels";

export const metadata: Metadata = { title: "Controlled document", robots: { index: false, follow: false } };
export const instant = false;

type Detail = {
  document: ControlledDocument; versions: ControlledDocument[]; activity: HistoryEntry[];
  can: { new_version: boolean; withdraw: boolean; verify: boolean }; verify_blocked_reason: string | null;
};

const BUYER_LINKED = ["buyer", "order", "shipment", "payment"];
const OWNER_PAGES: Record<string, string> = {
  manufacturer: authRoutes.adminManufacturers, product: authRoutes.adminProducts, batch: authRoutes.adminInventory,
  buyer: authRoutes.adminBuyers, order: authRoutes.adminOrders, shipment: authRoutes.adminShipments, payment: authRoutes.adminPayments,
};

export default function DocumentPage({ params }: PageProps<"/admin/documents/[id]">) {
  return (
    <Suspense fallback={<PageSkeleton label="Loading the document…" />}>
      <DocumentView params={params} />
    </Suspense>
  );
}

async function DocumentView({ params }: { params: PageProps<"/admin/documents/[id]">["params"] }) {
  const { id } = await params;
  const me = await requireUser({ next: `${authRoutes.adminDocuments}/${id}`, staff: true, module: "documents" });
  let d: Detail;
  try {
    const data = await backendGet<Detail>(`/api/admin/documents/${encodeURIComponent(id)}`);
    if (!data) notFound();
    d = data;
  } catch (error) {
    if (error instanceof BackendError && (error.status === 404 || error.status === 403)) notFound();
    throw error;
  }
  const doc = d.document;
  const v = doc.verification;
  const ownerPage = OWNER_PAGES[doc.owner.type];
  const current = d.versions.find((x) => x.status === "active");

  return (
    <AdminFrame me={me} section="documents" eyebrow={`${docTypeLabel(doc.document_type)} · version ${doc.version}`} title={doc.title}
      header={
        <div className="mt-4 flex flex-wrap items-center gap-3 text-sm">
          <DocState state={doc.status === "active" ? doc.state : doc.status} />
          <a href={`/api/admin/documents/${doc.id}/file`} className="inline-flex items-center gap-1.5 font-semibold text-brand-800 hover:underline">
            <Download className="h-4 w-4" aria-hidden="true" />Download (logged)
          </a>
          <Link href={`${authRoutes.adminDocuments}?owner_type=${doc.owner.type}&owner_id=${doc.owner.id}`} className="font-semibold text-brand-800 hover:underline">Other documents of this {ownerLabels[doc.owner.type]?.toLowerCase()}</Link>
        </div>
      }>
      <div className="grid gap-6 lg:grid-cols-12">
        <div className="min-w-0 space-y-6 lg:col-span-8">
          {doc.status !== "active" ? (
            <Notice tone="caution" title={doc.status === "withdrawn" ? "This document was withdrawn" : "This is an earlier version"}>
              {doc.status === "withdrawn" && doc.withdrawn ? `${doc.withdrawn.by ?? "Staff"} withdrew it on ${formatDate(doc.withdrawn.at)}: ${doc.withdrawn.reason}` : null}
              {doc.status === "superseded" && current ? <>It was replaced by <Link href={`${authRoutes.adminDocuments}/${current.id}`} className="font-semibold underline">version {current.version}</Link>. It no longer counts for compliance checks.</> : null}
            </Notice>
          ) : doc.expired ? (
            <Notice tone="caution" title="This document has expired">It no longer satisfies any compliance requirement. Upload the current document as a new version.</Notice>
          ) : null}

          <Panel title="Versions" id="versions" description="Every version stays on record until its retention date.">
            <DocumentTable rows={d.versions} owner={false} empty="No versions." />
          </Panel>

          {d.can.new_version ? (
            <Panel title="Upload a new version" id="new-version" description="Use this for a renewal or correction. This version becomes superseded and the new one needs verification again.">
              <ApiForm endpoint="/api/admin/documents" multipart="payload" fileKey="document" submitLabel="Upload new version" success="New version uploaded."
                redirectTo={`${authRoutes.adminDocuments}/{id}`} idFrom="document.id"
                extra={{ owner_type: doc.owner.type, owner_id: doc.owner.id, document_type: doc.document_type, supersedes: doc.id }}
                fields={[
                  { name: "title", label: "Title", defaultValue: doc.title, wide: true },
                  { name: "reference_number", label: "Reference or certificate number", optional: true, defaultValue: doc.reference_number ?? "" },
                  { name: "issued_by", label: "Issued by", optional: true, defaultValue: doc.issued_by ?? "" },
                  { name: "issue_date", label: "Issue date", type: "date", optional: true },
                  { name: "expiry_date", label: "Expiry date", type: "date", optional: true },
                  ...(BUYER_LINKED.includes(doc.owner.type) ? [{ name: "buyer_visible", label: "Share with the buyer company in its portal", type: "checkbox" as const, defaultValue: Boolean(doc.buyer_visible), wide: true }] : []),
                  { name: "document", label: "File", type: "file" },
                ]} />
            </Panel>
          ) : null}

          <Panel title="Activity and access log" id="activity" description="Uploads, verifications, withdrawals and every download, across all versions.">
            <AuditHistory entries={d.activity} empty="No activity recorded." />
          </Panel>
        </div>

        <aside className="min-w-0 space-y-6 lg:col-span-4">
          <Panel title="Document" id="details">
            <DetailList rows={[
              ["Belongs to", ownerPage ? <Link key="o" href={`${ownerPage}/${doc.owner.id}`} className="font-semibold text-brand-800 hover:underline">{doc.owner.label ?? ownerLabels[doc.owner.type]}</Link> : doc.owner.label],
              ["Record type", ownerLabels[doc.owner.type]],
              ["Document type", docTypeLabel(doc.document_type)],
              ["Reference", doc.reference_number],
              ["Issued by", doc.issued_by],
              ["Issue date", formatDate(doc.issue_date)],
              ["Expiry", expiryText(doc)],
              ["File", `${doc.filename} · ${fileSize(doc.size)}`],
              ["SHA-256", doc.sha256 ? <code key="h" className="break-all text-xs">{doc.sha256}</code> : null],
              ["Uploaded", `${formatDateTime(doc.uploaded_at)} · ${doc.uploaded_by ?? ""}`],
              ["Verification", v ? [v.status === "pending" ? "Awaiting verification" : v.status === "verified" ? "Verified" : "Rejected", v.by, v.at ? formatDateTime(v.at) : null].filter(Boolean).join(" · ") : null],
              ["Verification note", v?.note],
              ["Shared with buyer", BUYER_LINKED.includes(doc.owner.type) ? (doc.buyer_visible ? "Yes, in the buyer portal" : "No") : "Not shareable"],
              ["Keep until", formatDate(doc.retention_until)],
            ]} />
          </Panel>

          {doc.status === "active" ? (
            <Panel title="Verify" id="verify" description="Check the file against the original and its issuer before verifying.">
              {d.can.verify ? (
                <ApiForm endpoint={`/api/admin/documents/${doc.id}/verify`} submitLabel="Record verification" success="Verification recorded."
                  fields={[
                    { name: "decision", label: "Outcome", type: "select", options: [{ value: "verified", label: "Verified" }, { value: "rejected", label: "Rejected" }] },
                    { name: "note", label: "What you checked", type: "textarea", wide: true },
                  ]} />
              ) : (
                <p className="text-sm text-muted">{d.verify_blocked_reason ?? "Your role cannot verify this kind of document."}</p>
              )}
            </Panel>
          ) : null}

          {d.can.withdraw ? (
            <Panel title="Withdraw" id="withdraw" description="For a document uploaded in error or no longer valid. It stays on record but stops counting.">
              <ApiForm endpoint={`/api/admin/documents/${doc.id}/withdraw`} submitLabel="Withdraw document" variant="danger" success="Withdrawn."
                fields={[{ name: "reason", label: "Reason", type: "textarea", wide: true }]} />
            </Panel>
          ) : null}
        </aside>
      </div>
    </AdminFrame>
  );
}
