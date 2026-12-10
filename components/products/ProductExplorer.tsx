"use client";

import Image from "next/image";
import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";
import { FilterX, Search, SlidersHorizontal } from "lucide-react";
import { useDeferredValue, useId } from "react";

import generalImage from "@/public/images/category-general-capsules-blister.jpg";
import specializedImage from "@/public/images/category-specialized-injectable-vials.jpg";
import {
  dosageForms,
  isDosageForm,
  isProductCategory,
  isTherapeuticCategory,
  productCategories,
  products,
  therapeuticCategories,
  type ProductCategory,
} from "@/lib/products";
import { routes } from "@/lib/site";
import { ProductCard } from "./ProductCard";

const categoryImages: Record<ProductCategory, { src: typeof generalImage; alt: string }> = {
  general: { src: generalImage, alt: "Capsules sealed in clear blister packaging on a teal surface" },
  specialized: { src: specializedImage, alt: "Glass pharmaceutical vials with blue caps on a white surface" },
};

const selectClass =
  "block h-11 w-full appearance-none rounded-xl border border-line bg-white pl-3.5 pr-10 text-sm text-ink shadow-sm transition-[border-color,box-shadow] hover:border-brand-800/30 focus:border-accent-500 focus:outline-none focus:ring-4 focus:ring-accent-500/15";

/**
 * Searchable, filterable catalogue. The URL query string is the single source
 * of truth (`?q=&category=&form=&therapy=`), so filtered views can be shared,
 * bookmarked and restored with the back button.
 */
export function ProductExplorer() {
  const params = useSearchParams();
  const pathname = usePathname();
  const ids = useId();

  const query = params.get("q") ?? "";
  const categoryParam = params.get("category");
  const formParam = params.get("form");
  const therapyParam = params.get("therapy");
  const category = isProductCategory(categoryParam) ? categoryParam : null;
  const form = isDosageForm(formParam) ? formParam : null;
  const therapy = isTherapeuticCategory(therapyParam) ? therapyParam : null;

  // Keep typing responsive: filter against a deferred copy of the query.
  const deferredQuery = useDeferredValue(query);
  const needle = deferredQuery.trim().toLowerCase();

  const results = products.filter(
    (p) =>
      (!category || p.category === category) &&
      (!form || p.dosageForm === form) &&
      (!therapy || p.therapeuticCategory === therapy) &&
      (!needle ||
        [p.name, p.genericName, p.strength, p.therapeuticCategory, p.dosageForm].some((text) =>
          text.toLowerCase().includes(needle),
        )),
  );

  const update = (key: string, value: string | null) => {
    const next = new URLSearchParams(params.toString());
    if (value) next.set(key, value);
    else next.delete(key);
    const search = next.toString();
    // Next.js syncs native history updates with useSearchParams, without a server round trip.
    window.history.replaceState(null, "", search ? `${pathname}?${search}` : pathname);
  };

  const hasFilters = Boolean(query || category || form || therapy);
  const clearAll = () => window.history.replaceState(null, "", pathname);

  return (
    <div>
      {/* Category cards double as the portfolio-category filter. */}
      <section aria-labelledby={`${ids}-categories`}>
        <h2 id={`${ids}-categories`} className="sr-only">
          Product categories
        </h2>
        <ul className="grid gap-5 md:grid-cols-2">
          {(Object.keys(productCategories) as ProductCategory[]).map((key) => {
            const active = category === key;
            const count = products.filter((p) => p.category === key).length;
            return (
              <li key={key}>
                <Link
                  href={active ? routes.products : `${routes.products}?category=${key}`}
                  scroll={false}
                  aria-current={active ? "true" : undefined}
                  className={`group flex h-full overflow-hidden rounded-2xl border bg-white shadow-[var(--shadow-card)] transition-[border-color,box-shadow] duration-300 hover:shadow-[var(--shadow-card-hover)] ${
                    active ? "border-accent-500 ring-2 ring-accent-500/30" : "border-line hover:border-accent-300"
                  }`}
                >
                  <span className="relative w-32 shrink-0 overflow-hidden sm:w-40">
                    <Image
                      src={categoryImages[key].src}
                      alt={categoryImages[key].alt}
                      fill
                      placeholder="blur"
                      sizes="160px"
                      className="object-cover transition-transform duration-700 group-hover:scale-105 motion-reduce:transition-none"
                    />
                  </span>
                  <span className="flex flex-1 flex-col justify-center p-5">
                    <span className="text-xs font-semibold uppercase tracking-[0.14em] text-accent-600">
                      {active ? "Selected category" : `${count} demonstration listings`}
                    </span>
                    <span className="mt-1 text-lg font-bold text-brand-900">{productCategories[key].label}</span>
                    <span className="mt-1 text-sm leading-relaxed text-muted">{productCategories[key].description}</span>
                    {active ? <span className="mt-2 text-xs font-semibold text-brand-800">Select again to show all</span> : null}
                  </span>
                </Link>
              </li>
            );
          })}
        </ul>
      </section>

      {/* Search and filters */}
      <section aria-labelledby={`${ids}-filters`} className="mt-10 rounded-2xl border border-line bg-surface p-4 sm:p-5">
        <h2 id={`${ids}-filters`} className="flex items-center gap-2 text-sm font-semibold text-brand-900">
          <SlidersHorizontal className="h-4 w-4 text-accent-600" aria-hidden="true" />
          Search and filter
        </h2>
        <div className="mt-4 grid gap-4 md:grid-cols-2 lg:grid-cols-[1.4fr_1fr_1fr_1fr]">
          <div>
            <label htmlFor={`${ids}-q`} className="block text-xs font-semibold uppercase tracking-wider text-muted">
              Search
            </label>
            <div className="relative mt-1.5">
              <Search className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-muted" aria-hidden="true" />
              <input
                id={`${ids}-q`}
                type="search"
                value={query}
                onChange={(event) => update("q", event.target.value)}
                placeholder="Name, generic name or strength"
                className="block h-11 w-full rounded-xl border border-line bg-white pl-10 pr-3.5 text-sm text-ink shadow-sm transition-[border-color,box-shadow] placeholder:text-muted/70 hover:border-brand-800/30 focus:border-accent-500 focus:outline-none focus:ring-4 focus:ring-accent-500/15"
              />
            </div>
          </div>
          <FilterSelect
            id={`${ids}-category`}
            label="Category"
            value={category ?? ""}
            onChange={(value) => update("category", value)}
            options={(Object.keys(productCategories) as ProductCategory[]).map((k) => ({ value: k, label: productCategories[k].label }))}
            allLabel="All categories"
          />
          <FilterSelect
            id={`${ids}-form`}
            label="Dosage form"
            value={form ?? ""}
            onChange={(value) => update("form", value)}
            options={dosageForms.map((f) => ({ value: f, label: f }))}
            allLabel="All dosage forms"
          />
          <FilterSelect
            id={`${ids}-therapy`}
            label="Therapeutic category"
            value={therapy ?? ""}
            onChange={(value) => update("therapy", value)}
            options={therapeuticCategories.map((t) => ({ value: t, label: t }))}
            allLabel="All therapeutic categories"
          />
        </div>
      </section>

      {/* Results */}
      <section aria-labelledby={`${ids}-results`} className="mt-8">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 id={`${ids}-results`} className="text-sm text-muted" aria-live="polite" aria-atomic="true">
            Showing <span className="font-semibold text-brand-900">{results.length}</span> of {products.length} demonstration
            listings
          </h2>
          {hasFilters ? (
            <button
              type="button"
              onClick={clearAll}
              className="inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-sm font-semibold text-accent-600 transition-colors hover:bg-mist hover:text-accent-700"
            >
              <FilterX className="h-4 w-4" aria-hidden="true" />
              Clear filters
            </button>
          ) : null}
        </div>

        {results.length > 0 ? (
          <ul className="mt-5 grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
            {results.map((product) => (
              <li key={product.slug}>
                <ProductCard product={product} />
              </li>
            ))}
          </ul>
        ) : (
          <div className="mt-5 rounded-2xl border border-dashed border-brand-800/20 bg-white px-6 py-14 text-center">
            <p className="text-lg font-semibold text-brand-900">No listings match these filters</p>
            <p className="mx-auto mt-2 max-w-md text-sm leading-relaxed text-muted">
              Try a different search term or clear the filters. Looking for something not listed? Our team can
              review sourcing for products outside this demonstration catalogue.
            </p>
            <div className="mt-6 flex flex-col items-center justify-center gap-3 sm:flex-row">
              <button
                type="button"
                onClick={clearAll}
                className="inline-flex h-11 items-center gap-2 rounded-xl border border-brand-800/25 bg-white px-5 text-sm font-semibold text-brand-800 hover:border-brand-800 hover:bg-brand-50"
              >
                <FilterX className="h-4 w-4" aria-hidden="true" />
                Clear filters
              </button>
              <Link
                href={routes.requestQuote}
                className="inline-flex h-11 items-center rounded-xl bg-accent-600 px-5 text-sm font-semibold text-white hover:bg-accent-700"
              >
                Request a product
              </Link>
            </div>
          </div>
        )}
      </section>
    </div>
  );
}

type FilterSelectProps = {
  id: string;
  label: string;
  value: string;
  onChange: (value: string | null) => void;
  options: { value: string; label: string }[];
  allLabel: string;
};

function FilterSelect({ id, label, value, onChange, options, allLabel }: FilterSelectProps) {
  return (
    <div>
      <label htmlFor={id} className="block text-xs font-semibold uppercase tracking-wider text-muted">
        {label}
      </label>
      <div className="relative mt-1.5">
        <select id={id} value={value} onChange={(event) => onChange(event.target.value || null)} className={selectClass}>
          <option value="">{allLabel}</option>
          {options.map((option) => (
            <option key={option.value} value={option.value}>
              {option.label}
            </option>
          ))}
        </select>
        <svg
          viewBox="0 0 16 16"
          className="pointer-events-none absolute right-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-muted"
          aria-hidden="true"
        >
          <path d="M4 6l4 4 4-4" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
      </div>
    </div>
  );
}

/** Suspense fallback while the explorer reads the URL query. */
export function ProductExplorerSkeleton() {
  return (
    <div aria-busy="true">
      <span className="sr-only">Loading product catalogue…</span>
      <div className="grid gap-5 md:grid-cols-2">
        {[0, 1].map((i) => (
          <div key={i} className="h-36 animate-pulse rounded-2xl bg-mist motion-reduce:animate-none" />
        ))}
      </div>
      <div className="mt-10 h-28 animate-pulse rounded-2xl bg-mist motion-reduce:animate-none" />
      <div className="mt-8 grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
        {[0, 1, 2, 3, 4, 5].map((i) => (
          <div key={i} className="h-72 animate-pulse rounded-2xl bg-mist motion-reduce:animate-none" />
        ))}
      </div>
    </div>
  );
}
