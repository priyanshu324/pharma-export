import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { Suspense } from "react";

import { DetailList, Panel } from "@/components/account/PortalHeader";
import { ApiForm } from "@/components/admin/ApiForm";
import { AdminFrame, SimpleTable } from "@/components/admin/Kit";
import { AuditHistory, DocState, DocumentTable } from "@/components/compliance/Parts";
import { PageSkeleton } from "@/components/layout/PageSkeleton";
import { StatusPill } from "@/components/rfq/Display";
import { Notice } from "@/components/ui/Notice";
import { authRoutes } from "@/lib/auth/options";
import { BackendError, backendGet, requireUser } from "@/lib/auth/server";
import {
  decisionLabels, docTypeLabel, eligibilityLabels, eligibilityTone, profileLabels, registrationLabels, scopeLabels,
  type ControlledDocument, type HistoryEntry, type RequirementCheck,
} from "@/lib/compliance/labels";
import { opts, verificationLabels } from "@/lib/ops/labels";
import { formatDate, formatDateTime } from "@/lib/portal/labels";

export const metadata: Metadata = { title: "Eligibility review", robots: { index: false, follow: false } };
export const instant = false;

type Record_ = {
  id: string; status: string; version: number;
  product: { id: string; name: string | null; strength: string | null; generic_name: string | null; dosage_form: string | null; therapeutic_category: string | null; status: string | null };
  manufacturer: { id: string; name: string | null; verification: string };
  country: { code: string; name: string; verification_status: string | null; rules_version: number | null };
  origins: { code: string; name: string; verification_status: string }[];
  registration: { status: string; number: string | null; expiry: string | null };
  note: string | null; reviewer: string | null; decided_at: string | null; approved_at: string | null; valid_until: string | null;
  rules_version: number | null; rules_changed: boolean;
  requirements: RequirementCheck[]; restrictions: { country: string; rule: string }[]; approval_problems: string[];
  evidence: ControlledDocument[]; history: HistoryEntry[]; can_decide: boolean; decisions: string[];
};

export default function EligibilityRecordPage({ params }: PageProps<"/admin/compliance/eligibility/[id]">) {
  return (
    <Suspense fallback={<PageSkeleton label="Loading the eligibility review…" />}>
      <RecordView params={params} />
    </Suspense>
  );
}

async function RecordView({ params }: { params: PageProps<"/admin/compliance/eligibility/[id]">["params"] }) {
  const { id } = await params;
  const me = await requireUser({ next: `${authRoutes.adminEligibility}/${id}`, staff: true, module: "eligibility" });
  let r: Record_;
  try {
    const data = await backendGet<{ record: Record_ }>(`/api/admin/compliance/eligibility/${encodeURIComponent(id)}`);
    if (!data) notFound();
    r = data.record;
  } catch (error) {
    if (error instanceof BackendError && error.status === 404) notFound();
    throw error;
  }
  const productName = [r.product.name, r.product.strength].filter(Boolean).join(" ");
  const ownerId = (scope: string) => (scope === "manufacturer" ? r.manufacturer.id : r.product.id);
  const decisionOptions = r.decisions.map((value) => ({ value, label: decisionLabels[value] ?? value }));

  return (
    <AdminFrame me={me} section="compliance" eyebrow={`Eligibility · ${r.country.name}`} title={productName || "Product"}
      header={
        <div className="mt-4 flex flex-wrap items-center gap-3 text-sm">
          <StatusPill label={eligibilityLabels[r.status] ?? r.status} tone={r.rules_changed ? "danger" : eligibilityTone(r.status)} />
          {r.valid_until ? <span className="text-muted">Review by {formatDate(r.valid_until)}</span> : null}
          <Link href={`${authRoutes.adminEligibility}?country=${r.country.code}`} className="font-semibold text-brand-800 hover:underline">Back to the matrix</Link>
        </div>
      }>
      <div className="grid gap-6 lg:grid-cols-12">
        <div className="min-w-0 space-y-6 lg:col-span-8">
          {r.rules_changed ? (
            <Notice tone="caution" title="The country rules changed after this approval">
              This approval was given under rules version {r.rules_version}; the {r.country.name} profile is now on version {r.country.rules_version}. Quotations and orders are blocked until you review it again.
            </Notice>
          ) : null}

          <Panel title="Required documents" id="requirements" description="Documents the country profiles name for this product and its manufacturer. Mandatory ones must be verified by a second person and current.">
            <SimpleTable rows={r.requirements} minWidth={680} caption="Document checks" empty="The country profiles name no product or manufacturer documents."
              columns={[
                { header: "Document", cell: (c) => <>{docTypeLabel(c.document_type)}<span className="block text-xs text-muted">{scopeLabels[c.scope]} · {c.country} rules{c.mandatory ? "" : " · advisory"}</span></> },
                { header: "On file", cell: (c) => c.document
                  ? <Link href={`${authRoutes.adminDocuments}/${c.document.id}`} className="text-brand-800 hover:underline">{c.document.title} (v{c.document.version})<span className="block text-xs text-muted">{c.document.expiry_date ? `Expires ${formatDate(c.document.expiry_date)}` : "No expiry"}</span></Link>
                  : <Link href={`${authRoutes.adminDocuments}?owner_type=${c.scope}&owner_id=${ownerId(c.scope)}&document_type=${c.document_type}#upload`} className="font-semibold text-brand-800 hover:underline">Upload</Link> },
                { header: "State", cell: (c) => <DocState state={c.state} /> },
              ]} />
          </Panel>

          {r.restrictions.length ? (
            <Panel title="Country restrictions" id="restrictions" description="Confirm you checked these before approving.">
              <ul className="space-y-2 text-sm text-ink">
                {r.restrictions.map((x, i) => <li key={i} className="rounded-2xl border border-amber-300/70 bg-amber-50 p-3"><span className="font-semibold">{x.country}:</span> {x.rule}</li>)}
              </ul>
            </Panel>
          ) : null}

          {r.can_decide ? (
            <Panel title="Record a decision" id="decide" description="Your decision, the registration details and your note are kept in the audit history.">
              {r.approval_problems.length ? (
                <Notice tone="caution" title="Approval is not possible yet" className="mb-4">
                  <ul className="mt-1 list-disc space-y-1 pl-5">{r.approval_problems.map((p) => <li key={p}>{p}</li>)}</ul>
                  <p className="mt-2">You can still record that the review is under way, that information is required, or a restriction or rejection.</p>
                </Notice>
              ) : null}
              <ApiForm endpoint={`/api/admin/compliance/eligibility/${r.id}/decision`} extra={{ version: r.version }} submitLabel="Record decision" success="Decision recorded."
                fields={[
                  { name: "status", label: "Decision", type: "select", options: decisionOptions },
                  { name: "registration_status", label: `Product registration in ${r.country.name}`, type: "select", options: opts(registrationLabels), defaultValue: r.registration.status },
                  { name: "registration_number", label: "Registration number", optional: true, defaultValue: r.registration.number ?? "" },
                  { name: "registration_expiry", label: "Registration expiry", type: "date", optional: true, defaultValue: r.registration.expiry ?? "" },
                  ...(r.restrictions.length ? [{ name: "restrictions_acknowledged", label: "I checked the country restrictions that apply to this product", type: "checkbox" as const, wide: true }] : []),
                  { name: "note", label: "Basis for the decision", type: "textarea", wide: true, hint: "What you checked and where. Shown to colleagues when a quotation or order is blocked." },
                ]} />
            </Panel>
          ) : null}

          {r.evidence.length ? (
            <Panel title="Evidence for the current approval" id="evidence" description="The verified document versions this approval rests on. The approval expires with the earliest of them.">
              <DocumentTable rows={r.evidence} owner={false} empty="None." />
            </Panel>
          ) : null}
        </div>

        <aside className="min-w-0 space-y-6 lg:col-span-4">
          <Panel title="Record" id="record">
            <DetailList rows={[
              ["Product", <Link key="p" href={`${authRoutes.adminProducts}/${r.product.id}`} className="font-semibold text-brand-800 hover:underline">{productName}</Link>],
              ["Generic name", r.product.generic_name],
              ["Dosage form", r.product.dosage_form],
              ["Therapeutic category", r.product.therapeutic_category],
              ["Manufacturer", <Link key="m" href={`${authRoutes.adminManufacturers}/${r.manufacturer.id}`} className="text-brand-800 hover:underline">{r.manufacturer.name} · {verificationLabels[r.manufacturer.verification] ?? r.manufacturer.verification}</Link>],
              ["Destination", <Link key="c" href={`${authRoutes.adminCompliance}/countries/${r.country.code}`} className="text-brand-800 hover:underline">{r.country.name} · profile {profileLabels[r.country.verification_status ?? ""]?.toLowerCase() ?? "missing"}</Link>],
              ["Export origin", r.origins.map((o) => `${o.name} (${profileLabels[o.verification_status]?.toLowerCase()})`).join(", ") || "None recorded"],
              ["Registration", [registrationLabels[r.registration.status], r.registration.number, r.registration.expiry ? `expires ${formatDate(r.registration.expiry)}` : null].filter(Boolean).join(" · ")],
              ["Reviewer", r.reviewer],
              ["Decided", formatDateTime(r.decided_at)],
              ["Approved", formatDateTime(r.approved_at)],
              ["Review by", formatDate(r.valid_until)],
              ["Note", r.note ? <span className="whitespace-pre-line">{r.note}</span> : null],
            ]} />
          </Panel>
          <Panel title="Audit history" id="history"><AuditHistory entries={r.history} /></Panel>
        </aside>
      </div>
    </AdminFrame>
  );
}
