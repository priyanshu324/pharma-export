import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { Suspense } from "react";

import { DetailList, Panel } from "@/components/account/PortalHeader";
import { ArchiveDialog } from "@/components/admin/Manage";
import { ApiForm } from "@/components/admin/ApiForm";
import { AdminFrame, RowLink, SimpleTable } from "@/components/admin/Kit";
import { PageSkeleton } from "@/components/layout/PageSkeleton";
import { DocumentList, StatusPill } from "@/components/rfq/Display";
import { can } from "@/lib/auth/capabilities";
import { authRoutes } from "@/lib/auth/options";
import { BackendError, backendGet, requireUser } from "@/lib/auth/server";
import { productDocTypes, productFields, type ProductValues } from "@/lib/ops/forms";
import { batchStatusLabels, batchTone } from "@/lib/ops/labels";
import { formatDate, numberFormat } from "@/lib/portal/labels";
import type { RfqDocument } from "@/lib/rfq/types";

export const metadata: Metadata = { title: "Product", robots: { index: false, follow: false } };
export const instant = false;

type Product = ProductValues & { id: string; name: string; strength: string; status: string; manufacturer: { id: string; name: string | null };
  on_hand: number; available: number; is_demo: boolean; documents: RfqDocument[]; can_manage: boolean; archived_at: string | null;
  batch_list: { id: string; batch_number: string; expiry_date: string; status: string; on_hand: number | null; available: number }[] };

export default function ProductPage({ params }: PageProps<"/admin/products/[id]">) {
  return (
    <Suspense fallback={<PageSkeleton label="Loading the product…" />}>
      <ProductView params={params} />
    </Suspense>
  );
}

async function ProductView({ params }: { params: PageProps<"/admin/products/[id]">["params"] }) {
  const { id } = await params;
  const me = await requireUser({ next: `${authRoutes.adminProducts}/${id}`, staff: true, module: "products" });
  let p: Product;
  try {
    const data = await backendGet<{ product: Product }>(`/api/admin/products/${encodeURIComponent(id)}`);
    if (!data) notFound();
    p = data.product;
  } catch (error) {
    if (error instanceof BackendError && error.status === 404) notFound();
    throw error;
  }
  const editable = can(me, "products", "edit") && p.status !== "archived";
  const [terms, manufacturers] = editable
    ? await Promise.all([backendGet<{ items: { kind: string; value: string; status: string }[] }>("/api/admin/catalogue-terms"), backendGet<{ items: { id: string; name: string }[] }>("/api/admin/manufacturers")])
    : [null, null];
  const current = (kind: string) => (kind === "dosage_form" ? p.dosage_form : p.therapeutic_category);
  const options = (kind: string) => (terms?.items ?? []).filter((t) => t.kind === kind && (t.status === "active" || t.value === current(kind))).map((t) => ({ value: t.value, label: t.value }));
  return (
    <AdminFrame me={me} section="products" eyebrow={p.generic_name ?? "Product"} title={`${p.name} ${p.strength}`}
      header={<div className="mt-4"><StatusPill label={p.status} tone={p.status === "active" ? "success" : "muted"} /></div>}>
      <div className="grid gap-6 lg:grid-cols-12">
        <div className="min-w-0 space-y-6 lg:col-span-8">
          {terms && manufacturers ? (
            <Panel title="Edit product" id="edit">
              <ApiForm endpoint={`/api/admin/products/${p.id}`} method="PUT" submitLabel="Save changes" success="Product saved."
                fields={productFields({ dosage: options("dosage_form"), therapeutic: options("therapeutic_category"), manufacturers: manufacturers.items.map((m) => ({ value: m.id, label: m.name })) },
                  { ...p, manufacturer_id: p.manufacturer.id })} />
            </Panel>
          ) : null}
          <Panel title="Batches" id="batches">
            <SimpleTable rows={p.batch_list} minWidth={520} caption="Batches of this product" empty="No batches yet."
              columns={[
                { header: "Batch", cell: (b) => <RowLink href={`${authRoutes.adminInventory}/${b.id}`}>{b.batch_number}</RowLink> },
                { header: "Expiry", cell: (b) => formatDate(b.expiry_date) },
                { header: "On hand", align: "right", cell: (b) => numberFormat.format(b.on_hand ?? 0) },
                { header: "Available", align: "right", cell: (b) => numberFormat.format(b.available) },
                { header: "Status", cell: (b) => <StatusPill label={batchStatusLabels[b.status]} tone={batchTone(b.status)} /> },
              ]} />
          </Panel>
        </div>
        <aside className="min-w-0 space-y-6 lg:col-span-4">
          <Panel title="Summary" id="summary">
            <DetailList rows={[["Manufacturer", p.manufacturer.name], ["Markets", (p.eligible_countries ?? []).join(", ") || "None"],
              ["On hand", numberFormat.format(p.on_hand)], ["Available to sell", numberFormat.format(p.available)],
              ["Low-stock level", p.reorder_level != null ? numberFormat.format(p.reorder_level) : "Not set"], ["Archived", p.archived_at ? formatDate(p.archived_at) : null]]} />
          </Panel>
          <Panel title="Documentation" id="docs">
            <DocumentList documents={p.documents} hrefBase={`/api/admin/products/${p.id}/documents`} />
            {can(me, "products", "edit") ? (
              <div className="mt-4">
                <ApiForm endpoint={`/api/admin/products/${p.id}/documents`} multipart="files" submitLabel="Upload" success="Uploaded."
                  fields={[{ name: "document", label: "Document", type: "file", docTypes: productDocTypes }]} />
              </div>
            ) : null}
          </Panel>
          {can(me, "products", "archive") ? (
            <Panel title={p.status === "archived" ? "Restore" : "Archive"} id="archive"
              description={p.status === "archived" ? "Restores it as inactive." : "Archived products leave the buyer catalogue; history keeps them. Refused while stock is reserved or open orders include it."}>
              {p.status === "archived" ? (
                <ArchiveDialog restore endpoint={`/api/admin/products/${p.id}/restore`} label="Restore product" confirm="Restore this product as inactive?" />
              ) : (
                <ArchiveDialog endpoint={`/api/admin/products/${p.id}/archive`} label="Archive product"
                  confirm="Archive this product? It leaves the buyer catalogue and cannot be edited until restored." />
              )}
            </Panel>
          ) : null}
        </aside>
      </div>
    </AdminFrame>
  );
}
