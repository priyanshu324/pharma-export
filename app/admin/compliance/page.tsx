import type { Metadata } from "next";
import Link from "next/link";
import { Suspense } from "react";

import { Panel } from "@/components/account/PortalHeader";
import { ApiForm } from "@/components/admin/ApiForm";
import { AdminFrame, SimpleTable } from "@/components/admin/Kit";
import { PageSkeleton } from "@/components/layout/PageSkeleton";
import { StatusPill } from "@/components/rfq/Display";
import { Notice } from "@/components/ui/Notice";
import { can } from "@/lib/auth/capabilities";
import { authRoutes } from "@/lib/auth/options";
import { backendGet, requireUser } from "@/lib/auth/server";
import { eligibilityLabels, profileLabels, profileTone, roleLabels } from "@/lib/compliance/labels";
import { opts } from "@/lib/ops/labels";
import { formatDate } from "@/lib/portal/labels";

export const metadata: Metadata = { title: "Compliance", robots: { index: false, follow: false } };
export const instant = false;

type Country = {
  code: string; name: string; roles: string[]; authority: { name: string; website: string | null };
  verification_status: string; last_reviewed_at: string | null; reviewed_by: string | null; rules_version: number;
  required_documents: unknown[]; product_restrictions: unknown[]; source_references: unknown[];
  eligibility_counts: Record<string, number>;
};

export default function CompliancePage() {
  return (
    <Suspense fallback={<PageSkeleton label="Loading country profiles…" />}>
      <ComplianceView />
    </Suspense>
  );
}

async function ComplianceView() {
  const me = await requireUser({ next: authRoutes.adminCompliance, staff: true, module: "compliance" });
  const data = await backendGet<{ items: Country[]; can_manage: boolean }>("/api/admin/compliance/countries");
  const countries = data?.items ?? [];
  const unverified = countries.filter((c) => c.verification_status !== "verified");
  return (
    <AdminFrame me={me} section="compliance" eyebrow="Regulatory compliance" title="Country profiles"
      header={
        <div className="mt-4 flex flex-wrap gap-3 text-sm">
          <Link href={authRoutes.adminEligibility} className="font-semibold text-brand-800 hover:underline">Product–country eligibility</Link>
          <Link href={authRoutes.adminDocuments} className="font-semibold text-brand-800 hover:underline">Document register</Link>
          <Link href={`${authRoutes.adminCompliance}/shelf-life`} className="font-semibold text-brand-800 hover:underline">Minimum shelf life</Link>
        </div>
      }>
      <div className="space-y-6">
        <Notice tone="info" title="These records support human compliance decisions">
          The system does not decide whether a product may legally be exported or imported. A product counts as eligible for a country only after a
          compliance reviewer approves it against a verified country profile and verified, unexpired documents. Rules change, so record the official
          source for every requirement and review profiles regularly.
        </Notice>
        {unverified.length ? (
          <Notice tone="caution">
            Quotations, orders and shipments for {unverified.map((c) => c.name).join(", ")} are blocked until compliance verifies {unverified.length === 1 ? "that profile" : "those profiles"}.
          </Notice>
        ) : null}
        <SimpleTable rows={countries} minWidth={900} caption="Country regulatory profiles" empty="No country profiles yet."
          columns={[
            { header: "Country", cell: (c) => (
              <>
                <Link href={`${authRoutes.adminCompliance}/countries/${c.code}`} className="font-semibold text-brand-800 underline-offset-2 hover:underline">{c.name}</Link>
                <span className="block text-xs text-muted">{c.code} · {c.roles.map((r) => roleLabels[r] ?? r).join(", ")}</span>
              </>
            ) },
            { header: "Regulatory authority", cell: (c) => c.authority.name },
            { header: "Rules", cell: (c) => <span className="text-xs text-muted">{c.required_documents.length} required documents · {c.product_restrictions.length} restrictions · {c.source_references.length} sources · rules v{c.rules_version}</span> },
            { header: "Profile", cell: (c) => <StatusPill label={profileLabels[c.verification_status] ?? c.verification_status} tone={profileTone(c.verification_status)} /> },
            { header: "Last reviewed", cell: (c) => <>{formatDate(c.last_reviewed_at)}<span className="block text-xs text-muted">{c.reviewed_by ?? ""}</span></> },
            { header: "Eligibility", cell: (c) => c.roles.includes("destination")
              ? <span className="text-xs text-muted">{Object.entries(c.eligibility_counts).map(([s, n]) => `${eligibilityLabels[s] ?? s}: ${n}`).join(" · ") || "No reviews yet"}</span>
              : <span className="text-xs text-muted">Not a destination</span> },
          ]} />
        {can(me, "compliance", "create") ? (
          <Panel title="Add a country profile" id="add" description="New profiles start unverified. Record the requirements and official sources, then verify the profile.">
            <ApiForm endpoint="/api/admin/compliance/countries" submitLabel="Add profile" redirectTo={`${authRoutes.adminCompliance}/countries/{id}`} idFrom="profile.code"
              fields={[
                { name: "code", label: "ISO country code (2 letters)", placeholder: "e.g. BD" },
                { name: "name", label: "Country name" },
                { name: "authority_name", label: "Regulatory authority", wide: true },
                { name: "roles", label: "Role", type: "multiselect", options: opts(roleLabels), wide: true },
                { name: "reason", label: "Reason for adding", type: "textarea", wide: true },
              ]} />
          </Panel>
        ) : null}
      </div>
    </AdminFrame>
  );
}
