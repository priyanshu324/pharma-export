import type { Metadata } from "next";
import { Suspense } from "react";

import { AdminFrame, FilterChips, Pager, RowLink, SimpleTable, pageOf, pick } from "@/components/admin/Kit";
import { PageSkeleton } from "@/components/layout/PageSkeleton";
import { authRoutes } from "@/lib/auth/options";
import { backendGet, requireUser } from "@/lib/auth/server";
import { adjustmentReasonLabels, movementLabels } from "@/lib/ops/labels";
import type { Movement, Paged } from "@/lib/ops/types";
import { formatDateTime } from "@/lib/portal/labels";

export const metadata: Metadata = { title: "Stock ledger", robots: { index: false, follow: false } };

export default function LedgerPage({ searchParams }: PageProps<"/admin/inventory/ledger">) {
  return (
    <Suspense fallback={<PageSkeleton label="Loading the ledger…" />}>
      <Ledger searchParams={searchParams} />
    </Suspense>
  );
}

async function Ledger({ searchParams }: { searchParams: PageProps<"/admin/inventory/ledger">["searchParams"] }) {
  const me = await requireUser({ next: `${authRoutes.adminInventory}/ledger`, staff: true, module: "inventory" });
  const params = await searchParams;
  const type = Object.hasOwn(movementLabels, pick(params.type)) ? pick(params.type) : "";
  const page = pageOf(params.page);
  const data = await backendGet<Paged<Movement>>(`/api/admin/stock-movements?page=${page}${type ? `&type=${type}` : ""}`);
  if (!data) return null;
  return (
    <AdminFrame me={me} section="inventory" title="Stock movement ledger">
      <FilterChips base={`${authRoutes.adminInventory}/ledger`} param="type" current={type}
        options={[{ value: "", label: "All movements" }, ...Object.entries(movementLabels).map(([value, label]) => ({ value, label }))]} />
      <div className="mt-6">
        <SimpleTable rows={data.items} minWidth={900} caption={`Stock movements, ${data.total} in total, newest first`} empty="No movements."
          columns={[
            { header: "When", cell: (m) => formatDateTime(m.created_at) },
            { header: "Batch", cell: (m) => <RowLink href={`${authRoutes.adminInventory}/${m.batch?.id}`} sub={`${m.product?.name ?? ""} ${m.product?.strength ?? ""} · #${m.seq}`}>{m.batch?.batch_number}</RowLink> },
            { header: "Movement", cell: (m) => <>{movementLabels[m.type]}<span className="block text-xs text-muted">{[m.location, m.to_location && `to ${m.to_location}`].filter(Boolean).join(" ")}</span></> },
            { header: "Quantity", align: "right", cell: (m) => `${m.quantity} ${m.batch?.unit ?? ""}` },
            { header: "Balance after", align: "right", cell: (m) => `${m.balance_after.on_hand} on hand · ${m.balance_after.available} free` },
            { header: "Reference", cell: (m) => <>{m.reference?.label ?? "—"}{m.reason ? <span className="block text-xs text-muted">{adjustmentReasonLabels[m.reason]}</span> : null}</> },
            { header: "By", cell: (m) => m.actor ?? "System" },
          ]} />
      </div>
      <Pager page={page} pages={Math.max(1, Math.ceil(data.total / data.page_size))} href={(p) => `${authRoutes.adminInventory}/ledger?page=${p}${type ? `&type=${type}` : ""}`} />
    </AdminFrame>
  );
}
