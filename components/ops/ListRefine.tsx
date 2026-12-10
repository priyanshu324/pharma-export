import Link from "next/link";

import type { Refine, SearchSpec } from "@/lib/ops/search";

const control = "mt-1 h-10 w-full rounded-xl border border-line bg-white px-3 text-sm font-normal text-ink";
const labelClass = "text-sm font-semibold text-brand-900";

/**
 * Date range and sort for the buyers, RFQs, quotations and orders lists (P7). A plain GET form, so the choice lives in the
 * URL and the backend applies it in the database (it validates every value again). The list's own search and status
 * are kept as hidden fields; Clear keeps them too.
 */
export function ListRefine({ action, spec, refine, keep }: {
  action: string;
  spec: SearchSpec;
  refine: Refine;
  keep: Record<string, string>;
}) {
  const kept = Object.entries(keep).filter(([, v]) => v);
  const clear = kept.length ? `${action}?${new URLSearchParams(Object.fromEntries(kept))}` : action;
  return (
    <form action={action} method="get" aria-label="Date range and sort order"
      className="grid gap-3 rounded-3xl border border-line bg-white p-4 shadow-[var(--shadow-card)] sm:grid-cols-2 lg:grid-cols-5">
      {kept.map(([k, v]) => <input key={k} type="hidden" name={k} value={v} />)}
      <label className={labelClass}>Date
        <select name="date_field" defaultValue={refine.date_field || spec.dateFields[0].value} className={control}>
          {spec.dateFields.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
        </select>
      </label>
      <label className={labelClass}>From<input type="date" name="from" defaultValue={refine.from} className={control} /></label>
      <label className={labelClass}>To<input type="date" name="to" defaultValue={refine.to} className={control} /></label>
      <label className={labelClass}>Sort
        <select name="sort" defaultValue={refine.sort || spec.sorts[0].value} className={control}>
          {spec.sorts.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
        </select>
      </label>
      <div className="flex flex-wrap items-end gap-2">
        <button type="submit" className="h-10 rounded-xl bg-brand-800 px-4 text-sm font-semibold text-white hover:bg-brand-900">Apply</button>
        {refine.from || refine.to || refine.sort ? (
          <Link href={clear} className="inline-flex h-10 items-center rounded-xl px-4 text-sm font-semibold text-brand-800 hover:bg-mist">Clear</Link>
        ) : null}
      </div>
    </form>
  );
}
