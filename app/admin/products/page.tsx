import type { Metadata } from "next";
import { Suspense } from "react";

import { Panel } from "@/components/account/PortalHeader";
import { ApiForm } from "@/components/admin/ApiForm";
import { ExportLink, CreateLink, ListToolbar, SearchForm, exportHref } from "@/components/admin/Manage";
import { AdminFrame, FilterChips, Pager, RowLink, SimpleTable, pageOf, pick } from "@/components/admin/Kit";
import { PageSkeleton } from "@/components/layout/PageSkeleton";
import { StatusPill } from "@/components/rfq/Display";
import { can } from "@/lib/auth/capabilities";
import { authRoutes } from "@/lib/auth/options";
import { backendGet, requireUser } from "@/lib/auth/server";
import { productFields } from "@/lib/ops/forms";
import type { Paged } from "@/lib/ops/types";
import { numberFormat } from "@/lib/portal/labels";

export const metadata: Metadata = { title: "Products", robots: { index: false, follow: false } };

type ProductRow = { id: string; name: string; generic_name: string; strength: string; dosage_form: string; therapeutic_category: string; status: string;
  manufacturer: { name: string | null }; eligible_countries: string[]; available: number; reorder_level: number | null; is_demo: boolean };
type Term = { id: string; kind: string; value: string; status: string; in_use: boolean };

export default function ProductsPage({ searchParams }: PageProps<"/admin/products">) {
  return (
    <Suspense fallback={<PageSkeleton label="Loading products…" />}>
      <Products searchParams={searchParams} />
    </Suspense>
  );
}

async function Products({ searchParams }: { searchParams: PageProps<"/admin/products">["searchParams"] }) {
  const me = await requireUser({ next: authRoutes.adminProducts, staff: true, module: "products" });
  const params = await searchParams;
  const status = ["active", "inactive", "archived"].includes(pick(params.status)) ? pick(params.status) : "";
  const q = pick(params.q).slice(0, 80);
  const page = pageOf(params.page);
  const filters = new URLSearchParams({ ...(status ? { status } : {}), ...(q ? { q } : {}) });
  const data = await backendGet<Paged<ProductRow> & { can_manage: boolean }>(`/api/admin/products?page=${page}${filters.size ? `&${filters}` : ""}`);
  if (!data) return null;
  const [terms, manufacturers] = can(me, "products", "create")
    ? await Promise.all([backendGet<{ items: Term[] }>("/api/admin/catalogue-terms"), backendGet<{ items: { id: string; name: string }[] }>("/api/admin/manufacturers")])
    : [null, null];
  const active = (kind: string) => (terms?.items ?? []).filter((t) => t.kind === kind && t.status === "active").map((t) => ({ value: t.value, label: t.value }));
  return (
    <AdminFrame me={me} section="products" title="Products">
      <div className="space-y-6">
        <ListToolbar description="Archived products leave the buyer catalogue but stay on every RFQ, quotation, order and batch that used them."
          search={<SearchForm action={authRoutes.adminProducts} q={q} placeholder="Name, generic name or slug" keep={{ status }} />}
          actions={<>
            <ExportLink me={me} module="products" href={exportHref("/api/admin/exports/products", { status, q })} />
            <CreateLink me={me} module="products" href="#new-product" label="Add product" />
          </>} />
        <FilterChips base={authRoutes.adminProducts} param="status" current={status} extra={q ? { q } : {}}
          options={[{ value: "", label: "Current" }, { value: "active", label: "Active" }, { value: "inactive", label: "Inactive" }, { value: "archived", label: "Archived" }]} />
        <SimpleTable rows={data.items} caption={`Products, ${data.total} in total`} empty="No products."
          columns={[
            { header: "Product", cell: (p) => <RowLink href={`${authRoutes.adminProducts}/${p.id}`} sub={`${p.generic_name}${p.is_demo ? " · demonstration" : ""}`}>{p.name} {p.strength}</RowLink> },
            { header: "Form and category", cell: (p) => <>{p.dosage_form}<span className="block text-xs text-muted">{p.therapeutic_category}</span></> },
            { header: "Manufacturer", cell: (p) => p.manufacturer.name ?? "—" },
            { header: "Markets", cell: (p) => p.eligible_countries.join(", ") || "None" },
            { header: "Available", align: "right", cell: (p) => <span className={p.reorder_level && p.available < p.reorder_level ? "font-semibold text-red-800" : ""}>{numberFormat.format(p.available)}</span> },
            { header: "Status", cell: (p) => <StatusPill label={p.status} tone={p.status === "active" ? "success" : p.status === "archived" ? "muted" : "neutral"} /> },
          ]} />
        <Pager page={page} pages={Math.max(1, Math.ceil(data.total / data.page_size))} href={(p) => `${authRoutes.adminProducts}?page=${p}${filters.size ? `&${filters}` : ""}`} />
        {can(me, "products", "create") && terms && manufacturers ? (
          <>
            <Panel title="Add a product" id="new-product">
              <ApiForm endpoint="/api/admin/products" redirectTo={`${authRoutes.adminProducts}/{id}`} idFrom="product.id" submitLabel="Create product"
                fields={productFields({ dosage: active("dosage_form"), therapeutic: active("therapeutic_category"), manufacturers: manufacturers.items.map((m) => ({ value: m.id, label: m.name })) })} />
            </Panel>
            <Panel title="Dosage forms and therapeutic categories" id="terms" description="The managed lists that products and buyer filters use. Archived entries stay on existing products.">
              <div className="grid gap-6 md:grid-cols-2">
                {[["dosage_form", "Dosage forms", "New dosage form"], ["therapeutic_category", "Therapeutic categories", "New therapeutic category"]].map(([kind, title, label]) => (
                  <div key={kind}>
                    <h3 className="text-sm font-semibold text-brand-900">{title}</h3>
                    <ul className="mt-2 space-y-1.5 text-sm">
                      {terms.items.filter((t) => t.kind === kind).map((t) => (
                        <li key={t.id} className="flex items-center justify-between gap-3">
                          <span className={t.status === "archived" ? "text-muted line-through" : "text-ink"}>{t.value}{t.in_use ? <span className="text-xs text-muted"> · in use</span> : null}</span>
                          <ApiForm endpoint={`/api/admin/catalogue-terms/${t.id}/${t.status === "archived" ? "restore" : "archive"}`} fields={[]} variant="secondary"
                            submitLabel={t.status === "archived" ? "Restore" : "Archive"} success="Updated." />
                        </li>
                      ))}
                    </ul>
                    <div className="mt-3">
                      <ApiForm endpoint="/api/admin/catalogue-terms" extra={{ kind }} fields={[{ name: "value", label }]} submitLabel="Add" variant="secondary" success="Added." />
                    </div>
                  </div>
                ))}
              </div>
            </Panel>
          </>
        ) : null}
      </div>
    </AdminFrame>
  );
}
