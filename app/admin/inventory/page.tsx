import type { Metadata } from "next";
import Link from "next/link";
import { Suspense } from "react";

import { Panel } from "@/components/account/PortalHeader";
import { ApiForm } from "@/components/admin/ApiForm";
import { AdminFrame, FilterChips, Pager, RowLink, SimpleTable, pageOf, pick } from "@/components/admin/Kit";
import { ExportLink, exportHref } from "@/components/admin/Manage";
import { PageSkeleton } from "@/components/layout/PageSkeleton";
import { StatusPill } from "@/components/rfq/Display";
import { can } from "@/lib/auth/capabilities";
import { authRoutes } from "@/lib/auth/options";
import { backendGet, requireUser } from "@/lib/auth/server";
import { batchStatusLabels, batchTone, qualityLabels } from "@/lib/ops/labels";
import type { BatchRow, Paged, Warehouse } from "@/lib/ops/types";
import { formatDate, numberFormat } from "@/lib/portal/labels";
import { unitLabels } from "@/lib/rfq/labels";

export const metadata: Metadata = { title: "Inventory", robots: { index: false, follow: false } };

type Alerts = {
  low_stock: { product_id: string; name: string; strength: string; available: number; reorder_level: number }[];
  near_expiry: BatchRow[]; expired: BatchRow[]; quarantined: BatchRow[]; unreleased: BatchRow[];
  discrepancies: { batch_id: string; batch_number: string; product: string | null; problems: string[] }[]; near_expiry_days: number;
};

export default function InventoryPage({ searchParams }: PageProps<"/admin/inventory">) {
  return (
    <Suspense fallback={<PageSkeleton label="Loading inventory…" />}>
      <Inventory searchParams={searchParams} />
    </Suspense>
  );
}

const qty = (b: BatchRow, n: number | null) => `${numberFormat.format(n ?? 0)} ${unitLabels[b.unit] ?? b.unit}`;

async function Inventory({ searchParams }: { searchParams: PageProps<"/admin/inventory">["searchParams"] }) {
  const me = await requireUser({ next: authRoutes.adminInventory, staff: true, module: "inventory" });
  const params = await searchParams;
  const status = Object.hasOwn(batchStatusLabels, pick(params.status)) ? pick(params.status) : "";
  const q = pick(params.q).slice(0, 60);
  const page = pageOf(params.page);
  const query = new URLSearchParams({ page: String(page), ...(status ? { status } : {}), ...(q ? { q } : {}) });
  const canManage = can(me, "inventory", "create");
  const [data, alerts, products, warehouses] = await Promise.all([
    backendGet<Paged<BatchRow>>(`/api/admin/batches?${query}`),
    backendGet<Alerts>("/api/admin/inventory/alerts"),
    canManage ? backendGet<Paged<{ id: string; name: string; strength: string }>>("/api/admin/products?status=active&page_size=100") : null,
    canManage ? backendGet<{ items: Warehouse[] }>("/api/admin/warehouses") : null,
  ]);
  if (!data || !alerts) return null;
  const locations = (warehouses?.items ?? []).flatMap((w) => w.locations.filter((l) => l.status === "active").map((l) => ({ value: l.id, label: `${w.code} / ${l.code} (${l.type})` })));
  const alertList: [string, BatchRow[]][] = [
    [`Expiring within ${alerts.near_expiry_days} days`, alerts.near_expiry], ["Expired with stock", alerts.expired],
    ["Awaiting quality decision or release", alerts.unreleased], ["Blocked, or released stock still in quarantine", alerts.quarantined],
  ];
  return (
    <AdminFrame me={me} section="inventory" title="Inventory"
      header={<p className="mt-3 text-sm"><Link href={`${authRoutes.adminInventory}/ledger`} className="font-semibold text-brand-800 hover:underline">Open the stock movement ledger</Link></p>}>
      <div className="space-y-6">
        <Panel title="Alerts" id="alerts" description="Calculated from current stock every time this page loads.">
          <div className="grid gap-5 md:grid-cols-2">
            <div>
              <h3 className="text-sm font-semibold text-brand-900">Low stock ({alerts.low_stock.length})</h3>
              <ul className="mt-2 space-y-1 text-sm">
                {alerts.low_stock.map((l) => (
                  <li key={l.product_id}>
                    <Link href={`${authRoutes.adminProducts}/${l.product_id}`} className="font-semibold text-brand-800 hover:underline">{l.name} {l.strength}</Link>: {numberFormat.format(l.available)} available, reorder at {numberFormat.format(l.reorder_level)}
                  </li>
                ))}
                {!alerts.low_stock.length ? <li className="text-muted">None.</li> : null}
              </ul>
            </div>
            <div>
              <h3 className="text-sm font-semibold text-brand-900">Stock discrepancies ({alerts.discrepancies.length})</h3>
              <ul className="mt-2 space-y-1 text-sm">
                {alerts.discrepancies.map((d) => (
                  <li key={d.batch_id}><Link href={`${authRoutes.adminInventory}/${d.batch_id}`} className="font-semibold text-red-800 hover:underline">{d.batch_number}</Link>: {d.problems.join("; ")}</li>
                ))}
                {!alerts.discrepancies.length ? <li className="text-muted">None. Every batch reconciles with its ledger and reservations.</li> : null}
              </ul>
            </div>
            {alertList.map(([title, rows]) => (
              <div key={title}>
                <h3 className="text-sm font-semibold text-brand-900">{title} ({rows.length})</h3>
                <ul className="mt-2 space-y-1 text-sm">
                  {rows.slice(0, 8).map((b) => (
                    <li key={b.id}><Link href={`${authRoutes.adminInventory}/${b.id}`} className="font-semibold text-brand-800 hover:underline">{b.batch_number}</Link> · {b.product.name} · {qty(b, b.on_hand)} · expires {formatDate(b.expiry_date)}</li>
                  ))}
                  {!rows.length ? <li className="text-muted">None.</li> : null}
                  {rows.length > 8 ? <li className="text-muted">and {rows.length - 8} more</li> : null}
                </ul>
              </div>
            ))}
          </div>
        </Panel>

        {canManage && products && locations.length ? (
          <Panel title="Receive a new batch" id="receive" description="New batches arrive in quarantine with quality pending; compliance releases them.">
            <ApiForm endpoint="/api/admin/batches" redirectTo={`${authRoutes.adminInventory}/{id}`} idFrom="batch.id" submitLabel="Receive batch"
              fields={[
                { name: "product_id", label: "Product", type: "select", options: products.items.map((p) => ({ value: p.id, label: `${p.name} ${p.strength}` })) },
                { name: "batch_number", label: "Batch number" },
                { name: "manufacturing_date", label: "Manufacturing date", type: "date" },
                { name: "expiry_date", label: "Expiry date", type: "date" },
                { name: "quantity", label: "Quantity received", type: "int" },
                { name: "unit", label: "Unit", type: "select", options: Object.entries(unitLabels).map(([value, label]) => ({ value, label })) },
                { name: "location_id", label: "Receiving location", type: "select", options: locations },
                { name: "supplier_reference", label: "Supplier delivery reference", optional: true },
                { name: "note", label: "Note", type: "textarea", optional: true, wide: true },
              ]} />
          </Panel>
        ) : null}

        <div className="flex justify-end">
          <ExportLink me={me} module="inventory" href={exportHref("/api/admin/exports/inventory", { status, q })} label="Export batches CSV" />
        </div>
        <div className="flex flex-col gap-4 lg:flex-row lg:items-center lg:justify-between">
          <FilterChips base={authRoutes.adminInventory} param="status" current={status} extra={q ? { q } : {}}
            options={[{ value: "", label: "All batches" }, ...Object.entries(batchStatusLabels).map(([value, label]) => ({ value, label }))]} />
          <form action={authRoutes.adminInventory} className="flex gap-2">
            {status ? <input type="hidden" name="status" value={status} /> : null}
            <label htmlFor="batch-search" className="sr-only">Search batch or product</label>
            <input id="batch-search" name="q" defaultValue={q} placeholder="Batch or product" maxLength={60} className="h-10 min-w-0 rounded-xl border border-line bg-white px-3.5 text-sm" />
            <button type="submit" className="h-10 rounded-xl bg-brand-800 px-4 text-sm font-semibold text-white hover:bg-brand-900">Search</button>
          </form>
        </div>
        <SimpleTable rows={data.items} caption={`Batches, ${data.total} in total, earliest expiry first`} empty="No batches match."
          columns={[
            { header: "Batch", cell: (b) => <RowLink href={`${authRoutes.adminInventory}/${b.id}`} sub={b.is_demo ? "Demonstration" : undefined}>{b.batch_number}</RowLink> },
            { header: "Product", cell: (b) => `${b.product.name} ${b.product.strength}` },
            { header: "Expiry", cell: (b) => <span className={b.expired ? "font-semibold text-red-800" : ""}>{formatDate(b.expiry_date)}</span> },
            { header: "On hand", align: "right", cell: (b) => (b.managed ? qty(b, b.on_hand) : "Not ledgered") },
            { header: "Reserved", align: "right", cell: (b) => (b.managed ? qty(b, b.reserved) : "—") },
            { header: "Available", align: "right", cell: (b) => qty(b, b.available) },
            { header: "Status", cell: (b) => <><StatusPill label={batchStatusLabels[b.status]} tone={batchTone(b.status)} /><span className="mt-1 block text-xs text-muted">{qualityLabels[b.quality_status ?? ""] ?? ""}</span></> },
          ]} />
        <Pager page={page} pages={Math.max(1, Math.ceil(data.total / data.page_size))}
          href={(p) => `${authRoutes.adminInventory}?${new URLSearchParams({ page: String(p), ...(status ? { status } : {}), ...(q ? { q } : {}) })}`} />
      </div>
    </AdminFrame>
  );
}
