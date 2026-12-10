/**
 * Payment and shipment list search (Batch 2). The values mirror the backend whitelists in
 * backend/app/routers/admin_orders.py (PaymentSort, PaymentDateField, ShipmentSort, ShipmentDateField); the backend
 * validates every value again, so anything unknown here is simply dropped from the request.
 */

import { pick } from "@/components/admin/Kit";

type Option = { value: string; label: string };
type Params = Record<string, string | string[] | undefined>;

export type SearchSpec = { dateFields: Option[]; sorts: Option[] };

export const paymentSearch: SearchSpec = {
  dateFields: [{ value: "paid", label: "Payment date" }, { value: "recorded", label: "Date recorded" }],
  sorts: [
    { value: "recent", label: "Newest recorded" },
    { value: "oldest", label: "Oldest recorded" },
    { value: "paid_desc", label: "Payment date, latest first" },
    { value: "paid_asc", label: "Payment date, earliest first" },
  ],
};

export const shipmentSearch: SearchSpec = {
  dateFields: [
    { value: "created", label: "Date created" },
    { value: "dispatched", label: "Dispatch date" },
    { value: "eta", label: "ETA" },
    { value: "delivered", label: "Delivery date" },
  ],
  sorts: [
    { value: "updated", label: "Recently updated" },
    { value: "created", label: "Newest created" },
    { value: "eta", label: "ETA, earliest first" },
  ],
};

export type SearchFilters = { q: string; order: string; buyer: string; date_field: string; from: string; to: string; sort: string };

const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/;
const text = (v: string, max: number) => v.trim().slice(0, max);
const oneOf = (v: string, options: Option[]) => (options.some((o) => o.value === v) ? v : "");

/** The search filters from the page's URL, cleaned: unknown sorts or date fields and malformed dates are dropped. */
export function readSearch(params: Params, spec: SearchSpec): SearchFilters {
  const date = (v: string) => (ISO_DATE.test(v) ? v : "");
  return {
    q: text(pick(params.q), 100),
    order: text(pick(params.order), 40),
    buyer: text(pick(params.buyer), 100),
    date_field: oneOf(pick(params.date_field), spec.dateFields),
    from: date(pick(params.from)),
    to: date(pick(params.to)),
    sort: oneOf(pick(params.sort), spec.sorts),
  };
}

/** Whether any filter other than the status and sort is set (for "Clear" and the result line). */
export const isFiltered = (f: SearchFilters) => Boolean(f.q || f.order || f.buyer || f.from || f.to);

/** The filters as plain key/value pairs with only the values that are set (the date field only with a date range). */
export function searchEntries(f: SearchFilters): Record<string, string> {
  const out: Record<string, string> = {};
  for (const [k, v] of Object.entries(f)) if (v && (k !== "date_field" || f.from || f.to)) out[k] = v;
  return out;
}

/** Query string for the backend list and the pager: the set filters plus any extra values (status, page). */
export function searchQuery(f: SearchFilters, extra: Record<string, string | number> = {}): string {
  const all: Record<string, string> = { ...searchEntries(f) };
  for (const [k, v] of Object.entries(extra)) if (v !== "" && v !== undefined) all[k] = String(v);
  return new URLSearchParams(all).toString();
}

/* ---------------------------------------------------------------- P7: date range and sort on the other lists
 * Mirrors BuyerSort/BuyerDateField (admin.py), RfqSort/RfqDateField and QuotationSort/QuotationDateField (admin_rfqs.py),
 * OrderSort/OrderDateField (admin_orders.py). The first option of each is the backend default. */

export const buyerSearch: SearchSpec = {
  dateFields: [{ value: "submitted", label: "Date submitted" }, { value: "created", label: "Date registered" }],
  sorts: [
    { value: "submitted", label: "Newest submitted" },
    { value: "oldest", label: "Oldest submitted" },
    { value: "name", label: "Company name, A to Z" },
  ],
};

export const rfqSearch: SearchSpec = {
  dateFields: [{ value: "submitted", label: "Date submitted" }, { value: "updated", label: "Last updated" }],
  sorts: [
    { value: "submitted", label: "Newest submitted" },
    { value: "oldest", label: "Oldest submitted" },
    { value: "updated", label: "Recently updated" },
  ],
};

export const quotationSearch: SearchSpec = {
  dateFields: [{ value: "updated", label: "Last updated" }, { value: "created", label: "Date created" }, { value: "valid_until", label: "Valid until" }],
  sorts: [
    { value: "updated", label: "Recently updated" },
    { value: "created", label: "Newest created" },
    { value: "valid_until", label: "Expiring first" },
  ],
};

export const orderSearch: SearchSpec = {
  dateFields: [{ value: "created", label: "Date created" }, { value: "updated", label: "Last updated" }],
  sorts: [
    { value: "updated", label: "Recently updated" },
    { value: "created", label: "Newest created" },
    { value: "oldest", label: "Oldest created" },
  ],
};

export type Refine = Pick<SearchFilters, "date_field" | "from" | "to" | "sort">;

/** The date range and sort from the page's URL, cleaned like readSearch. */
export function readRefine(params: Params, spec: SearchSpec): Refine {
  const f = readSearch(params, spec);
  return { date_field: f.date_field, from: f.from, to: f.to, sort: f.sort };
}

/** The set values as key/value pairs for the backend, pager, status chips and export (the date field only with a range). */
export function refineEntries(r: Refine): Record<string, string> {
  const out: Record<string, string> = {};
  if (r.from || r.to) {
    if (r.date_field) out.date_field = r.date_field;
    if (r.from) out.from = r.from;
    if (r.to) out.to = r.to;
  }
  if (r.sort) out.sort = r.sort;
  return out;
}
