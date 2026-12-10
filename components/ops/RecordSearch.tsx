import Link from "next/link";

import type { SearchFilters, SearchSpec } from "@/lib/ops/search";

const control = "mt-1 h-10 w-full rounded-xl border border-line bg-white px-3 text-sm font-normal text-ink";
const labelClass = "text-sm font-semibold text-brand-900";

/**
 * Search form for the payment and shipment lists: a plain GET form, so the filters live in the URL and the backend
 * applies them in the database (it validates every value). Searching keeps the chosen status; Clear keeps it too.
 */
export function RecordSearch({ action, filters, spec, status, textLabel, textPlaceholder, filtered }: {
  action: string;
  filters: SearchFilters;
  spec: SearchSpec;
  status: string;
  textLabel: string;
  textPlaceholder: string;
  filtered: boolean;
}) {
  return (
    <form action={action} method="get" role="search"
      className="grid gap-3 rounded-3xl border border-line bg-white p-5 shadow-[var(--shadow-card)] sm:grid-cols-2 lg:grid-cols-4">
      {status ? <input type="hidden" name="status" value={status} /> : null}
      <label className={`${labelClass} sm:col-span-2`}>{textLabel}
        <input type="search" name="q" defaultValue={filters.q} placeholder={textPlaceholder} maxLength={100} className={control} />
      </label>
      <label className={labelClass}>Order reference
        <input name="order" defaultValue={filters.order} placeholder="SO-2026-00001" maxLength={40} className={control} />
      </label>
      <label className={labelClass}>Buyer company
        <input name="buyer" defaultValue={filters.buyer} placeholder="Part of the legal name" maxLength={100} className={control} />
      </label>
      <label className={labelClass}>Date
        <select name="date_field" defaultValue={filters.date_field || spec.dateFields[0].value} className={control}>
          {spec.dateFields.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
        </select>
      </label>
      <label className={labelClass}>From<input type="date" name="from" defaultValue={filters.from} className={control} /></label>
      <label className={labelClass}>To<input type="date" name="to" defaultValue={filters.to} className={control} /></label>
      <label className={labelClass}>Sort
        <select name="sort" defaultValue={filters.sort || spec.sorts[0].value} className={control}>
          {spec.sorts.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
        </select>
      </label>
      <div className="flex flex-wrap items-end gap-2 sm:col-span-2 lg:col-span-4">
        <button type="submit" className="h-10 rounded-xl bg-brand-800 px-4 text-sm font-semibold text-white hover:bg-brand-900">Search</button>
        {filtered || filters.sort ? (
          <Link href={status ? `${action}?status=${status}` : action}
            className="inline-flex h-10 items-center rounded-xl px-4 text-sm font-semibold text-brand-800 hover:bg-mist">Clear</Link>
        ) : null}
      </div>
    </form>
  );
}
