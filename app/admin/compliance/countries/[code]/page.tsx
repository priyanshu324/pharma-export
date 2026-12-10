import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { Suspense } from "react";

import { DetailList, Panel } from "@/components/account/PortalHeader";
import { ApiForm, type FieldSpec } from "@/components/admin/ApiForm";
import { AdminFrame, SimpleTable } from "@/components/admin/Kit";
import { AuditHistory } from "@/components/compliance/Parts";
import { PageSkeleton } from "@/components/layout/PageSkeleton";
import { StatusPill } from "@/components/rfq/Display";
import { Notice } from "@/components/ui/Notice";
import { can } from "@/lib/auth/capabilities";
import { authRoutes } from "@/lib/auth/options";
import { BackendError, backendGet, requireUser } from "@/lib/auth/server";
import { docTypeLabel, docTypeOptions, eligibilityLabels, profileLabels, profileTone, roleLabels, scopeLabels, type HistoryEntry } from "@/lib/compliance/labels";
import { opts } from "@/lib/ops/labels";
import { formatDate, formatDateTime } from "@/lib/portal/labels";

export const metadata: Metadata = { title: "Country profile", robots: { index: false, follow: false } };
export const instant = false;

type Profile = {
  code: string; name: string; roles: string[]; authority: { name: string; website: string | null };
  product_registration_requirements: string | null; importer_licence_requirements: string | null;
  required_documents: { id: string; scope: string; document_type: string; mandatory: boolean; note: string | null }[];
  product_restrictions: { id: string; product_id: string | null; product: string | null; therapeutic_category: string | null; rule: string }[];
  source_references: { id: string; title: string; url: string | null; accessed_on: string | null }[];
  verification_status: string; review_note: string | null; last_reviewed_at: string | null; reviewed_by: string | null;
  version: number; rules_version: number; updated_at: string;
};
type Detail = { profile: Profile; eligibility_counts: Record<string, number>; history: HistoryEntry[]; can_manage: boolean; document_types: Record<string, string[]> };
type MatrixRow = { product: { id: string; name: string; strength: string | null } };

const reasonField: FieldSpec = { name: "reason", label: "Reason for this change", type: "textarea", wide: true };

export default function CountryPage({ params }: PageProps<"/admin/compliance/countries/[code]">) {
  return (
    <Suspense fallback={<PageSkeleton label="Loading the country profile…" />}>
      <CountryView params={params} />
    </Suspense>
  );
}

function RemoveForm({ endpoint, version, label }: { endpoint: string; version: number; label: string }) {
  return (
    <details className="mt-2">
      <summary className="cursor-pointer text-xs font-semibold text-red-800">Remove</summary>
      <div className="mt-3 min-w-64">
        <ApiForm endpoint={endpoint} extra={{ version }} submitLabel={`Remove ${label}`} variant="danger" success="Removed." fields={[reasonField]} />
      </div>
    </details>
  );
}

async function CountryView({ params }: { params: PageProps<"/admin/compliance/countries/[code]">["params"] }) {
  const { code } = await params;
  const me = await requireUser({ next: `${authRoutes.adminCompliance}/countries/${code}`, staff: true, module: "compliance" });
  let d: Detail;
  try {
    const data = await backendGet<Detail>(`/api/admin/compliance/countries/${encodeURIComponent(code)}`);
    if (!data) notFound();
    d = data;
  } catch (error) {
    if (error instanceof BackendError && error.status === 404) notFound();
    throw error;
  }
  const p = d.profile;
  const base = `/api/admin/compliance/countries/${p.code}`;
  const v = { version: p.version };
  let products: { value: string; label: string }[] = [];
  let categories: { value: string; label: string }[] = [];
  if (can(me, "compliance", "edit")) {
    const matrix = await backendGet<{ items: MatrixRow[] }>("/api/admin/compliance/eligibility?page_size=100").catch(() => null);
    products = (matrix?.items ?? []).map((r) => ({ value: r.product.id, label: [r.product.name, r.product.strength].filter(Boolean).join(" ") }));
    const terms = await backendGet<{ items: { kind: string; value: string; status: string }[] }>("/api/admin/catalogue-terms").catch(() => null);
    categories = (terms?.items ?? []).filter((t) => t.kind === "therapeutic_category" && t.status === "active").map((t) => ({ value: t.value, label: t.value }));
  }

  return (
    <AdminFrame me={me} section="compliance" eyebrow={`Country profile · ${p.code}`} title={p.name}
      header={
        <div className="mt-4 flex flex-wrap items-center gap-3 text-sm">
          <StatusPill label={profileLabels[p.verification_status] ?? p.verification_status} tone={profileTone(p.verification_status)} />
          <span className="text-muted">Rules version {p.rules_version} · {p.roles.map((r) => roleLabels[r] ?? r).join(", ")}</span>
          <Link href={authRoutes.adminCompliance} className="font-semibold text-brand-800 hover:underline">All countries</Link>
        </div>
      }>
      <div className="grid gap-6 lg:grid-cols-12">
        <div className="min-w-0 space-y-6 lg:col-span-8">
          {p.verification_status !== "verified" ? (
            <Notice tone="caution" title={p.verification_status === "needs_review" ? "The rules changed after the last verification" : "This profile is not verified yet"}>
              Quotations, orders and shipments that involve {p.name} stay blocked until compliance reviews these rules against the official sources and verifies the profile.
              {p.verification_status === "needs_review" ? " Products approved under the earlier rules also need a fresh eligibility review." : ""}
            </Notice>
          ) : null}

          <Panel title="Required documents" id="requirements" description="What must be on file and verified before a product, buyer or shipment for this country can progress. Changing this list moves the rules version on.">
            <SimpleTable rows={p.required_documents} minWidth={620} caption="Required documents" empty="No document requirements recorded."
              columns={[
                { header: "Applies to", cell: (r) => scopeLabels[r.scope] ?? r.scope },
                { header: "Document", cell: (r) => <>{docTypeLabel(r.document_type)}{r.note ? <span className="block text-xs text-muted">{r.note}</span> : null}</> },
                { header: "Mandatory", cell: (r) => (r.mandatory ? "Yes" : "Advisory") },
                ...(can(me, "compliance", "edit") ? [{ header: "", cell: (r: Profile["required_documents"][number]) => <RemoveForm endpoint={`${base}/requirements/${r.id}/remove`} version={p.version} label="requirement" /> }] : []),
              ]} />
            {can(me, "compliance", "edit") ? (
              <div className="mt-4 space-y-3">
                {Object.entries(d.document_types).map(([scope, types]) => (
                  <details key={scope} className="rounded-2xl border border-line p-4">
                    <summary className="cursor-pointer text-sm font-semibold text-brand-900">Add a required {scopeLabels[scope]?.toLowerCase() ?? scope} document</summary>
                    <div className="mt-4">
                      <ApiForm endpoint={`${base}/requirements`} extra={{ ...v, scope }} submitLabel="Add requirement" success="Requirement added. The profile now needs review."
                        fields={[
                          { name: "document_type", label: "Document", type: "select", options: docTypeOptions(types) },
                          { name: "mandatory", label: "Mandatory (blocks progress until verified)", type: "checkbox", defaultValue: true },
                          { name: "note", label: "Note (what exactly is needed)", optional: true, wide: true },
                          reasonField,
                        ]} />
                    </div>
                  </details>
                ))}
              </div>
            ) : null}
          </Panel>

          <Panel title="Product restrictions" id="restrictions" description="Country rules for a specific product or therapeutic category. A reviewer must acknowledge them before approving.">
            <SimpleTable rows={p.product_restrictions} minWidth={560} caption="Product restrictions" empty="No restrictions recorded."
              columns={[
                { header: "Applies to", cell: (r) => r.product ?? (r.therapeutic_category ? `Category: ${r.therapeutic_category}` : "—") },
                { header: "Rule", cell: (r) => <span className="whitespace-pre-line">{r.rule}</span> },
                ...(can(me, "compliance", "edit") ? [{ header: "", cell: (r: Profile["product_restrictions"][number]) => <RemoveForm endpoint={`${base}/restrictions/${r.id}/remove`} version={p.version} label="restriction" /> }] : []),
              ]} />
            {can(me, "compliance", "edit") ? (
              <details className="mt-4 rounded-2xl border border-line p-4">
                <summary className="cursor-pointer text-sm font-semibold text-brand-900">Add a restriction</summary>
                <div className="mt-4">
                  <ApiForm endpoint={`${base}/restrictions`} extra={v} submitLabel="Add restriction" success="Restriction added. The profile now needs review."
                    fields={[
                      { name: "product_id", label: "Product", type: "select", options: products, optional: true },
                      { name: "therapeutic_category", label: "Or therapeutic category", type: "select", options: categories, optional: true },
                      { name: "rule", label: "Restriction", type: "textarea", wide: true },
                      reasonField,
                    ]} />
                </div>
              </details>
            ) : null}
          </Panel>

          <Panel title="Source references" id="sources" description="The official publications these rules were taken from. Verifying the profile needs at least one.">
            <SimpleTable rows={p.source_references} minWidth={520} caption="Source references" empty="No sources recorded."
              columns={[
                { header: "Source", cell: (s) => (s.url ? <a href={s.url} target="_blank" rel="noopener noreferrer" className="font-semibold text-brand-800 hover:underline">{s.title}</a> : s.title) },
                { header: "Accessed", cell: (s) => formatDate(s.accessed_on) },
                ...(can(me, "compliance", "edit") ? [{ header: "", cell: (s: Profile["source_references"][number]) => <RemoveForm endpoint={`${base}/sources/${s.id}/remove`} version={p.version} label="source" /> }] : []),
              ]} />
            {can(me, "compliance", "edit") ? (
              <details className="mt-4 rounded-2xl border border-line p-4">
                <summary className="cursor-pointer text-sm font-semibold text-brand-900">Add a source</summary>
                <div className="mt-4">
                  <ApiForm endpoint={`${base}/sources`} extra={v} submitLabel="Add source" success="Source added."
                    fields={[
                      { name: "title", label: "Title of the publication", wide: true },
                      { name: "url", label: "Official web address (https://)", optional: true },
                      { name: "accessed_on", label: "Accessed on", type: "date", optional: true },
                      reasonField,
                    ]} />
                </div>
              </details>
            ) : null}
          </Panel>

          {can(me, "compliance", "edit") ? (
            <Panel title="Edit profile details" id="edit" description="Changing the country's roles moves the rules version on.">
              <ApiForm endpoint={base} method="PUT" extra={v} submitLabel="Save details" success="Saved."
                fields={[
                  { name: "name", label: "Country name", defaultValue: p.name },
                  { name: "roles", label: "Role", type: "multiselect", options: opts(roleLabels), defaultValue: p.roles },
                  { name: "authority_name", label: "Regulatory authority", defaultValue: p.authority.name, wide: true },
                  { name: "authority_website", label: "Authority website (https://)", optional: true, defaultValue: p.authority.website ?? "", wide: true },
                  { name: "product_registration_requirements", label: "Product registration requirements", type: "textarea", optional: true, defaultValue: p.product_registration_requirements ?? "", wide: true },
                  { name: "importer_licence_requirements", label: "Importer licence requirements", type: "textarea", optional: true, defaultValue: p.importer_licence_requirements ?? "", wide: true },
                  reasonField,
                ]} />
            </Panel>
          ) : null}
        </div>

        <aside className="min-w-0 space-y-6 lg:col-span-4">
          <Panel title="Profile" id="profile">
            <DetailList rows={[
              ["Regulatory authority", p.authority.website ? <a href={p.authority.website} target="_blank" rel="noopener noreferrer" className="font-semibold text-brand-800 hover:underline">{p.authority.name}</a> : p.authority.name],
              ["Product registration", p.product_registration_requirements ? <span className="whitespace-pre-line">{p.product_registration_requirements}</span> : "Not recorded"],
              ["Importer licence", p.importer_licence_requirements ? <span className="whitespace-pre-line">{p.importer_licence_requirements}</span> : "Not recorded"],
              ["Last reviewed", p.last_reviewed_at ? `${formatDateTime(p.last_reviewed_at)} · ${p.reviewed_by ?? ""}` : "Never"],
              ["Review note", p.review_note],
              ["Eligibility", Object.entries(d.eligibility_counts).map(([s, n]) => `${eligibilityLabels[s] ?? s}: ${n}`).join(" · ") || "No reviews yet"],
            ]} />
          </Panel>
          {can(me, "compliance", "edit") ? (
            <Panel title="Review the profile" id="review" description="Verify only after checking every requirement against the official sources.">
              <ApiForm endpoint={`${base}/review`} extra={v} submitLabel="Record review" success="Review recorded."
                fields={[
                  { name: "status", label: "Outcome", type: "select", options: opts(profileLabels) },
                  { name: "note", label: "What you checked", type: "textarea", wide: true },
                ]} />
            </Panel>
          ) : null}
          <Panel title="Change history" id="history"><AuditHistory entries={d.history} /></Panel>
        </aside>
      </div>
    </AdminFrame>
  );
}
