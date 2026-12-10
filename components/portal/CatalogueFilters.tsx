"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { LoaderCircle, Search, SlidersHorizontal } from "lucide-react";
import { useTransition, type FormEvent } from "react";

import { SelectField } from "@/components/forms/fields";
import type { CatalogueFacets } from "@/lib/auth/types";
import { categoryLabel } from "@/lib/portal/labels";

export type FilterValues = {
  q: string;
  category: string;
  therapeutic_category: string;
  dosage_form: string;
  strength: string;
  manufacturer: string;
  country: string;
  available: string;
};

/**
 * A plain GET form (works without JavaScript). With JavaScript, any change
 * applies immediately and only non-empty filters go into the URL.
 */
export function CatalogueFilters({ facets, values }: { facets: CatalogueFacets; values: FilterValues }) {
  const router = useRouter();
  const pathname = usePathname();
  const [pending, startTransition] = useTransition();

  function apply(form: HTMLFormElement) {
    const params = new URLSearchParams();
    for (const [key, value] of new FormData(form).entries()) {
      if (typeof value === "string" && value.trim()) params.set(key, value.trim());
    }
    const query = params.toString();
    startTransition(() => router.push(query ? `${pathname}?${query}` : pathname, { scroll: false }));
  }

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    apply(event.currentTarget);
  }

  const select = (name: keyof FilterValues, label: string, options: { value: string; label: string }[], anyLabel: string) => (
    <SelectField
      key={`${name}-${values[name]}`}
      id={`filter-${name}`}
      name={name}
      label={label}
      defaultValue={values[name]}
      onChange={(e) => apply(e.currentTarget.form!)}
    >
      <option value="">{anyLabel}</option>
      {options.map((o) => (
        <option key={o.value} value={o.value}>{o.label}</option>
      ))}
    </SelectField>
  );

  return (
    <form role="search" action={pathname} method="get" onSubmit={onSubmit} aria-label="Filter the catalogue" aria-busy={pending || undefined}>
      <div className="flex items-center justify-between gap-3">
        <h2 className="flex items-center gap-2 text-sm font-bold uppercase tracking-wider text-brand-900">
          <SlidersHorizontal className="h-4 w-4" aria-hidden="true" /> Filters
        </h2>
        {pending ? <LoaderCircle className="h-4 w-4 animate-spin text-accent-600 motion-reduce:animate-none" aria-label="Updating results" /> : null}
      </div>

      <div className="mt-4">
        <label htmlFor="filter-q" className="block text-sm font-semibold text-brand-900">Search</label>
        <div className="relative mt-2">
          <input
            key={`q-${values.q}`}
            id="filter-q"
            name="q"
            type="search"
            defaultValue={values.q}
            maxLength={80}
            placeholder="Name or generic name"
            className="block h-12 w-full rounded-xl border border-line bg-white pl-4 pr-12 text-[0.9375rem] text-ink shadow-sm placeholder:text-muted/70 focus:border-accent-500 focus:outline-none focus:ring-4 focus:ring-accent-500/15"
          />
          <button type="submit" aria-label="Search" className="absolute inset-y-1 right-1 inline-flex w-10 items-center justify-center rounded-lg text-brand-800 hover:bg-mist">
            <Search className="h-4 w-4" aria-hidden="true" />
          </button>
        </div>
      </div>

      <div className="mt-5 grid gap-5 sm:grid-cols-2 lg:grid-cols-1">
        {select("category", "Product category", facets.categories.map((c) => ({ value: c, label: categoryLabel(c) })), "All categories")}
        {select("therapeutic_category", "Therapeutic category", facets.therapeutic_categories.map((t) => ({ value: t, label: t })), "All therapeutic categories")}
        {select("dosage_form", "Dosage form", facets.dosage_forms.map((d) => ({ value: d, label: d })), "All dosage forms")}
        {select("strength", "Strength", facets.strengths.map((s) => ({ value: s, label: s })), "All strengths")}
        {select("manufacturer", "Manufacturer", facets.manufacturers.map((m) => ({ value: m.id, label: m.name })), "All manufacturers")}
        {select(
          "country",
          "Country eligibility",
          facets.countries.map((c) => ({ value: c, label: c === facets.your_market ? `${c} (your market)` : c })),
          "Any market",
        )}
      </div>
      <p className="mt-2 text-xs text-muted">Some manufacturers are disclosed on request and are not listed here.</p>

      <label className="mt-5 flex cursor-pointer items-start gap-3 rounded-xl border border-line p-3.5 text-sm">
        <input
          key={`available-${values.available}`}
          type="checkbox"
          name="available"
          value="true"
          defaultChecked={values.available === "true"}
          onChange={(e) => apply(e.currentTarget.form!)}
          className="mt-0.5 h-4 w-4 shrink-0 accent-accent-600"
        />
        <span>
          <span className="block font-semibold text-ink">Batches available</span>
          <span className="block text-muted">Only products with released batches for your market.</span>
        </span>
      </label>

      <div className="mt-5 flex items-center gap-3">
        <button type="submit" className="inline-flex h-11 items-center rounded-xl bg-brand-800 px-5 text-sm font-semibold text-white hover:bg-brand-900">
          Apply filters
        </button>
        <Link href={pathname} scroll={false} className="text-sm font-semibold text-brand-800 underline-offset-2 hover:underline">
          Clear all
        </Link>
      </div>
    </form>
  );
}
