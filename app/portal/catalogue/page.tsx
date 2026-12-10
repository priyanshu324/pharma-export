import type { Metadata } from "next";
import Link from "next/link";
import { Suspense } from "react";

import { PortalHeader } from "@/components/account/PortalHeader";
import { PageSkeleton } from "@/components/layout/PageSkeleton";
import { CatalogueFilters, type FilterValues } from "@/components/portal/CatalogueFilters";
import { PortalLocked } from "@/components/portal/PortalLocked";
import { ProductTile } from "@/components/portal/ProductTile";
import { Container } from "@/components/ui/Container";
import { Notice } from "@/components/ui/Notice";
import { authRoutes } from "@/lib/auth/options";
import { BackendError, backendGet } from "@/lib/auth/server";
import type { CatalogueFacets, ProductPage } from "@/lib/auth/types";
import { numberFormat } from "@/lib/portal/labels";
import { portalTabs, requirePortal } from "@/lib/portal/server";

export const metadata: Metadata = { title: "Private catalogue", robots: { index: false, follow: false } };

const FILTER_KEYS = ["q", "category", "therapeutic_category", "dosage_form", "strength", "manufacturer", "country", "available"] as const;
const PAGE_SIZE = 12;

export default function CataloguePage({ searchParams }: PageProps<"/portal/catalogue">) {
  return (
    <Suspense fallback={<PageSkeleton label="Loading the private catalogue…" />}>
      <Catalogue searchParams={searchParams} />
    </Suspense>
  );
}

async function Catalogue({ searchParams }: { searchParams: PageProps<"/portal/catalogue">["searchParams"] }) {
  const { me, denied } = await requirePortal(authRoutes.catalogue);
  const params = await searchParams;
  const pick = (v: string | string[] | undefined) => ((Array.isArray(v) ? v[0] : v) ?? "").trim();

  const values = Object.fromEntries(FILTER_KEYS.map((k) => [k, pick(params[k])])) as FilterValues;
  const page = Math.max(1, Math.min(500, Number.parseInt(pick(params.page), 10) || 1));

  // Only non-empty filters are sent; the backend validates every value.
  const query = new URLSearchParams({ page: String(page), page_size: String(PAGE_SIZE) });
  for (const key of FILTER_KEYS) if (values[key]) query.set(key, values[key]);

  let facets: CatalogueFacets | null = null;
  let results: ProductPage | null = null;
  let invalid = false;
  if (!denied) {
    facets = await backendGet<CatalogueFacets>("/api/portal/catalogue/facets");
    try {
      results = await backendGet<ProductPage>(`/api/portal/products?${query}`);
    } catch (error) {
      if (!(error instanceof BackendError) || error.status !== 422) throw error;
      invalid = true;
    }
  }

  const pageHref = (n: number) => {
    const next = new URLSearchParams();
    for (const key of FILTER_KEYS) if (values[key]) next.set(key, values[key]);
    if (n > 1) next.set("page", String(n));
    const s = next.toString();
    return s ? `${authRoutes.catalogue}?${s}` : authRoutes.catalogue;
  };
  const activeFilters = FILTER_KEYS.filter((k) => values[k]).length;

  return (
    <>
      <PortalHeader me={me} eyebrow="Buyer portal" title="Private catalogue" tabs={portalTabs(me, "catalogue")} />
      <Container className="py-10 sm:py-14">
        {denied || !facets ? (
          <PortalLocked me={me} message={denied ?? "The catalogue is not available."} />
        ) : (
          <>
            <Notice tone="demo" title="Demonstration catalogue">
              Products, manufacturers, batches and quantities shown here are demonstration records for testing the portal. They do not
              represent current availability, manufacturers or regulatory approvals.
            </Notice>
            <div className="mt-8 grid gap-8 lg:grid-cols-12">
              <aside className="min-w-0 lg:col-span-4 xl:col-span-3">
                <div className="rounded-3xl border border-line bg-white p-5 shadow-[var(--shadow-card)] lg:sticky lg:top-[calc(var(--header-height)+1.5rem)]">
                  <CatalogueFilters facets={facets} values={values} />
                </div>
              </aside>

              <section aria-labelledby="results-title" className="min-w-0 lg:col-span-8 xl:col-span-9">
                <div className="flex flex-wrap items-baseline justify-between gap-2">
                  <h2 id="results-title" className="text-lg font-bold text-brand-900" aria-live="polite">
                    {invalid
                      ? "Some filters are not valid"
                      : `${numberFormat.format(results?.total ?? 0)} ${results?.total === 1 ? "product" : "products"}${activeFilters ? " match your filters" : ""}`}
                  </h2>
                  {facets.your_market ? <p className="text-sm text-muted">Your market: <strong className="text-ink">{facets.your_market}</strong></p> : null}
                </div>

                {invalid ? (
                  <p className="mt-4 text-sm text-muted">
                    The link contains a filter value we do not recognise.{" "}
                    <Link href={authRoutes.catalogue} className="font-semibold text-brand-800 underline-offset-2 hover:underline">Reset the filters</Link>
                  </p>
                ) : results && results.items.length ? (
                  <ul className="mt-5 grid gap-5 sm:grid-cols-2 xl:grid-cols-3">
                    {results.items.map((product) => (
                      <li key={product.id}>
                        <ProductTile product={product} />
                      </li>
                    ))}
                  </ul>
                ) : (
                  <div className="mt-5 rounded-2xl border border-dashed border-line bg-surface p-8 text-center text-sm text-muted">
                    No products match these filters.{" "}
                    <Link href={authRoutes.catalogue} className="font-semibold text-brand-800 underline-offset-2 hover:underline">Clear all filters</Link>
                  </div>
                )}

                {results && results.pages > 1 ? (
                  <nav aria-label="Pagination" className="mt-8 flex items-center justify-between gap-4 text-sm">
                    {results.page > 1 ? (
                      <Link href={pageHref(results.page - 1)} scroll={false} className="rounded-xl border border-line bg-white px-4 py-2 font-semibold text-brand-800 hover:bg-mist">
                        Previous
                      </Link>
                    ) : (
                      <span />
                    )}
                    <span className="text-muted">Page {results.page} of {results.pages}</span>
                    {results.page < results.pages ? (
                      <Link href={pageHref(results.page + 1)} scroll={false} className="rounded-xl border border-line bg-white px-4 py-2 font-semibold text-brand-800 hover:bg-mist">
                        Next
                      </Link>
                    ) : (
                      <span />
                    )}
                  </nav>
                ) : null}
              </section>
            </div>
          </>
        )}
      </Container>
    </>
  );
}
