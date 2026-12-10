import type { Metadata } from "next";
import { Suspense } from "react";

import { AdminFrame, FilterChips, Pager, RowLink, SimpleTable, pageOf, pick } from "@/components/admin/Kit";
import { ExportLink, ListToolbar, SearchForm, exportHref } from "@/components/admin/Manage";
import { ListRefine } from "@/components/ops/ListRefine";
import { PageSkeleton } from "@/components/layout/PageSkeleton";
import { StatusPill } from "@/components/rfq/Display";
import { authRoutes } from "@/lib/auth/options";
import { backendGet, requireUser } from "@/lib/auth/server";
import { orderSearch, readRefine, refineEntries } from "@/lib/ops/search";
import { orderStatusLabels, orderTone } from "@/lib/ops/labels";
import type { OrderRow, Paged } from "@/lib/ops/types";
import { formatDate } from "@/lib/portal/labels";
import { formatMoney } from "@/lib/rfq/money";

export const metadata: Metadata = { title: "Orders", robots: { index: false, follow: false } };

export default function AdminOrdersPage({ searchParams }: PageProps<"/admin/orders">) {
  return (
    <Suspense fallback={<PageSkeleton label="Loading orders…" />}>
      <Orders searchParams={searchParams} />
    </Suspense>
  );
}

async function Orders({ searchParams }: { searchParams: PageProps<"/admin/orders">["searchParams"] }) {
  const me = await requireUser({ next: authRoutes.adminOrders, staff: true, module: "orders" });
  const params = await searchParams;
  const status = Object.hasOwn(orderStatusLabels, pick(params.status)) ? pick(params.status) : "";
  const q = pick(params.q).slice(0, 100);
  const refine = readRefine(params, orderSearch);
  const extra = refineEntries(refine);
  const page = pageOf(params.page);
  const data = await backendGet<Paged<OrderRow>>(`/api/admin/orders?${new URLSearchParams({ page: String(page), ...(status ? { status } : {}), ...(q ? { q } : {}), ...extra })}`);
  if (!data) return null;
  const counts = data.status_counts ?? {};
  return (
    <AdminFrame me={me} section="orders" title="Sales orders">
      <div className="mb-5">
        <ListToolbar search={<SearchForm action={authRoutes.adminOrders} q={q} placeholder="Order, quotation or buyer" keep={{ status, ...extra }} />}
          actions={<ExportLink me={me} module="orders" href={exportHref("/api/admin/exports/orders", { status, q, ...extra })} />} />
      </div>
      <div className="mb-5">
        <ListRefine action={authRoutes.adminOrders} spec={orderSearch} refine={refine} keep={{ status, q }} />
      </div>
      <FilterChips
        base={authRoutes.adminOrders}
        param="status"
        current={status}
        extra={{ ...(q ? { q } : {}), ...extra }}
        options={[{ value: "", label: "All", count: Object.values(counts).reduce((a, b) => a + b, 0) },
          ...Object.entries(orderStatusLabels).map(([value, label]) => ({ value, label, count: counts[value] ?? 0 }))]}
      />
      <div className="mt-6">
        <SimpleTable
          rows={data.items}
          caption={`Sales orders, ${data.total} in total`}
          empty="No orders in this view. Orders are created from accepted quotations."
          columns={[
            { header: "Order", cell: (o) => <RowLink href={`${authRoutes.adminOrders}/${o.id}`} sub={`To ${o.destination_country ?? ""}`}>{o.reference}</RowLink> },
            { header: "Buyer", cell: (o) => o.buyer },
            { header: "Total", align: "right", cell: (o) => formatMoney(o.total, o.currency) },
            { header: "Created", cell: (o) => formatDate(o.created_at) },
            { header: "Status", cell: (o) => <StatusPill label={orderStatusLabels[o.status] ?? o.status} tone={orderTone(o.status)} /> },
          ]}
        />
      </div>
      <Pager page={page} pages={Math.max(1, Math.ceil(data.total / data.page_size))} href={(p) => `${authRoutes.adminOrders}?${new URLSearchParams({ page: String(p), ...(status ? { status } : {}), ...(q ? { q } : {}), ...extra })}`} />
    </AdminFrame>
  );
}
