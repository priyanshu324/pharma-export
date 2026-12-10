import type { Metadata } from "next";
import { Suspense } from "react";

import { Panel } from "@/components/account/PortalHeader";
import { ApiForm } from "@/components/admin/ApiForm";
import { AdminFrame, FilterChips, RowLink, SimpleTable, pick } from "@/components/admin/Kit";
import { CreateLink, ListToolbar, SearchForm } from "@/components/admin/Manage";
import { PageSkeleton } from "@/components/layout/PageSkeleton";
import { StatusPill } from "@/components/rfq/Display";
import { can } from "@/lib/auth/capabilities";
import { authRoutes } from "@/lib/auth/options";
import { backendGet, requireUser } from "@/lib/auth/server";
import type { Warehouse } from "@/lib/ops/types";
import { numberFormat } from "@/lib/portal/labels";

export const metadata: Metadata = { title: "Warehouses", robots: { index: false, follow: false } };

export default function WarehousesPage({ searchParams }: PageProps<"/admin/warehouses">) {
  return (
    <Suspense fallback={<PageSkeleton label="Loading warehouses…" />}>
      <Warehouses searchParams={searchParams} />
    </Suspense>
  );
}

async function Warehouses({ searchParams }: { searchParams: PageProps<"/admin/warehouses">["searchParams"] }) {
  const me = await requireUser({ next: authRoutes.adminWarehouses, staff: true, module: "warehouses" });
  const params = await searchParams;
  const status = ["active", "inactive"].includes(pick(params.status)) ? pick(params.status) : "";
  const q = pick(params.q).slice(0, 80);
  const query = new URLSearchParams({ ...(status ? { status } : {}), ...(q ? { q } : {}) });
  const data = await backendGet<{ items: Warehouse[]; can_manage: boolean }>(`/api/admin/warehouses?${query}`);
  if (!data) return null;
  const total = (w: Warehouse, key: "on_hand" | "reserved") => w.locations.reduce((sum, l) => sum + l[key], 0);
  return (
    <AdminFrame me={me} section="warehouses" title="Warehouses and storage locations">
      <div className="space-y-6">
        <ListToolbar description="Open a warehouse to edit it, manage its locations or deactivate it. A warehouse that still holds stock cannot be deactivated."
          search={<SearchForm action={authRoutes.adminWarehouses} q={q} placeholder="Code, name or country" keep={{ status }} />}
          actions={<CreateLink me={me} module="warehouses" href="#new-warehouse" label="Add warehouse" />} />
        <FilterChips base={authRoutes.adminWarehouses} param="status" current={status} extra={q ? { q } : {}}
          options={[{ value: "", label: "All" }, { value: "active", label: "Active" }, { value: "inactive", label: "Inactive" }]} />
        <SimpleTable rows={data.items} caption="Warehouses" empty={q || status ? "No warehouses match these filters." : "No warehouses yet."}
          columns={[
            { header: "Warehouse", cell: (w) => <RowLink href={`${authRoutes.adminWarehouses}/${w.id}`} sub={[w.country, w.is_demo && "Demonstration"].filter(Boolean).join(" · ")}>{w.code} · {w.name}</RowLink> },
            { header: "Licence", cell: (w) => w.licence_reference ?? "—" },
            { header: "Locations", align: "right", cell: (w) => w.locations.length },
            { header: "On hand", align: "right", cell: (w) => numberFormat.format(total(w, "on_hand")) },
            { header: "Reserved", align: "right", cell: (w) => numberFormat.format(total(w, "reserved")) },
            { header: "Status", cell: (w) => <StatusPill label={w.status === "active" ? "Active" : "Inactive"} tone={w.status === "active" ? "success" : "muted"} /> },
          ]} />
        {can(me, "warehouses", "create") ? (
          <Panel title="Add a warehouse" id="new-warehouse">
            <ApiForm endpoint="/api/admin/warehouses" redirectTo={`${authRoutes.adminWarehouses}/{id}`} idFrom="warehouse.id" submitLabel="Add warehouse"
              fields={[{ name: "code", label: "Code", placeholder: "KTM-1" }, { name: "name", label: "Name" }, { name: "country", label: "Country" },
                { name: "licence_reference", label: "Licence reference", optional: true }, { name: "address", label: "Address", type: "textarea", optional: true, wide: true }]} />
          </Panel>
        ) : null}
      </div>
    </AdminFrame>
  );
}
