import type { Metadata } from "next";
import { Suspense } from "react";

import { Panel } from "@/components/account/PortalHeader";
import { ApiForm } from "@/components/admin/ApiForm";
import { AdminFrame, FilterChips, RowLink, SimpleTable, pick } from "@/components/admin/Kit";
import { CreateLink, ExportLink, ListToolbar, SearchForm, exportHref } from "@/components/admin/Manage";
import { PageSkeleton } from "@/components/layout/PageSkeleton";
import { StatusPill } from "@/components/rfq/Display";
import { can } from "@/lib/auth/capabilities";
import { authRoutes } from "@/lib/auth/options";
import { backendGet, requireUser } from "@/lib/auth/server";
import { manufacturerFields } from "@/lib/ops/forms";
import { verificationLabels } from "@/lib/ops/labels";

export const metadata: Metadata = { title: "Manufacturers", robots: { index: false, follow: false } };

type Row = { id: string; name: string; country: string; disclosure: string; status: string; verification: { status: string }; product_count: number; is_demo: boolean };

export default function ManufacturersPage({ searchParams }: PageProps<"/admin/manufacturers">) {
  return (
    <Suspense fallback={<PageSkeleton label="Loading manufacturers…" />}>
      <Manufacturers searchParams={searchParams} />
    </Suspense>
  );
}

async function Manufacturers({ searchParams }: { searchParams: PageProps<"/admin/manufacturers">["searchParams"] }) {
  const me = await requireUser({ next: authRoutes.adminManufacturers, staff: true, module: "manufacturers" });
  const params = await searchParams;
  const status = pick(params.status) === "archived" ? "archived" : "";
  const verification = Object.hasOwn(verificationLabels, pick(params.verification)) ? pick(params.verification) : "";
  const q = pick(params.q).slice(0, 80);
  const filters = { status, verification, q };
  const query = new URLSearchParams(Object.entries(filters).filter(([, v]) => v));
  const data = await backendGet<{ items: Row[]; can_manage: boolean; status_counts: Record<string, number> }>(`/api/admin/manufacturers?${query}`);
  if (!data) return null;
  return (
    <AdminFrame me={me} section="manufacturers" title="Manufacturer directory">
      <div className="space-y-6">
        <ListToolbar description="Inventory and compliance keep this directory. Only compliance verifies a manufacturer. Archived manufacturers stay on every batch and order that used them."
          search={<SearchForm action={authRoutes.adminManufacturers} q={q} placeholder="Name, legal name or country" keep={{ status, verification }} />}
          actions={<>
            <ExportLink me={me} module="manufacturers" href={exportHref("/api/admin/exports/manufacturers", filters)} />
            <CreateLink me={me} module="manufacturers" href="#new" label="Add manufacturer" />
          </>} />
        <div className="flex flex-wrap gap-3">
          <FilterChips base={authRoutes.adminManufacturers} param="status" current={status} extra={{ verification, q }}
            options={[{ value: "", label: "Current", count: data.status_counts.active }, { value: "archived", label: "Archived", count: data.status_counts.archived ?? 0 }]} />
          <FilterChips base={authRoutes.adminManufacturers} param="verification" current={verification} extra={{ status, q }}
            options={[{ value: "", label: "Any verification" }, ...Object.entries(verificationLabels).map(([value, label]) => ({ value, label }))]} />
        </div>
        <SimpleTable rows={data.items} caption="Manufacturers" empty={q || verification ? "No manufacturers match these filters." : "No manufacturers."}
          columns={[
            { header: "Manufacturer", cell: (m) => <RowLink href={`${authRoutes.adminManufacturers}/${m.id}`} sub={m.is_demo ? "Demonstration" : undefined}>{m.name}</RowLink> },
            { header: "Country", cell: (m) => m.country },
            { header: "Products", align: "right", cell: (m) => m.product_count },
            { header: "Shown to buyers", cell: (m) => (m.disclosure === "buyers" ? "Yes" : "On request") },
            { header: "Verification", cell: (m) => <StatusPill label={verificationLabels[m.verification.status]} tone={m.verification.status === "verified" ? "success" : m.verification.status === "suspended" ? "danger" : "action"} /> },
            { header: "Status", cell: (m) => <StatusPill label={m.status === "archived" ? "Archived" : "Active"} tone={m.status === "archived" ? "muted" : "success"} /> },
          ]} />
        {can(me, "manufacturers", "create") ? (
          <Panel title="Add a manufacturer" id="new" description="Starts as unverified. Record its licences and upload the documents; compliance then verifies it.">
            <ApiForm endpoint="/api/admin/manufacturers" redirectTo={`${authRoutes.adminManufacturers}/{id}`} idFrom="manufacturer.id" submitLabel="Add manufacturer" fields={manufacturerFields()} />
          </Panel>
        ) : null}
      </div>
    </AdminFrame>
  );
}
