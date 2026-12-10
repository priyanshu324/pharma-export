import Image from "next/image";
import Link from "next/link";
import { notFound } from "next/navigation";
import type { Metadata } from "next";
import { Suspense } from "react";
import { ArrowLeft, ArrowRight, CircleCheck, CircleMinus, Lock, Package, Thermometer } from "lucide-react";

import generalImage from "@/public/images/category-general-capsules-blister.jpg";
import specializedImage from "@/public/images/category-specialized-injectable-vials.jpg";
import {
  DEMO_DATA_NOTICE,
  documentTypes,
  getProductBySlug,
  getRelatedProducts,
  productCategories,
  products,
  type DocumentKey,
} from "@/lib/products";
import { pageMetadata } from "@/lib/seo";
import { routes } from "@/lib/site";
import { PageSkeleton } from "@/components/layout/PageSkeleton";
import { dosageFormIcons, ProductCard } from "@/components/products/ProductCard";
import { ButtonLink } from "@/components/ui/Button";
import { Breadcrumbs } from "@/components/ui/Breadcrumbs";
import { Container } from "@/components/ui/Container";
import { Notice } from "@/components/ui/Notice";
import { Reveal } from "@/components/ui/Reveal";

export function generateStaticParams() {
  return products.map((product) => ({ slug: product.slug }));
}

export async function generateMetadata({ params }: PageProps<"/products/[slug]">): Promise<Metadata> {
  const { slug } = await params;
  const product = getProductBySlug(slug);
  if (!product) return { title: "Product not found" };
  return pageMetadata({
    title: `${product.name} ${product.strength}`,
    description: `${product.name} (${product.genericName}), ${product.strength}, ${product.dosageForm.toLowerCase()}. ${product.description}`,
    path: `${routes.products}/${product.slug}`,
  });
}

const DOCUMENT_ORDER: DocumentKey[] = ["coa", "specification", "gmp", "copp", "dossier", "stability"];

/**
 * The page shell stays URL-independent; the slug is read inside Suspense so
 * navigations can show the fallback instantly (Next.js instant navigation).
 */
export default function ProductDetailPage({ params }: PageProps<"/products/[slug]">) {
  return (
    <Suspense fallback={<PageSkeleton label="Loading product…" />}>
      <ProductDetail params={params} />
    </Suspense>
  );
}

async function ProductDetail({ params }: Pick<PageProps<"/products/[slug]">, "params">) {
  const { slug } = await params;
  const product = getProductBySlug(slug);
  if (!product) notFound();

  const Icon = dosageFormIcons[product.dosageForm];
  const image = product.category === "specialized" ? specializedImage : generalImage;
  const related = getRelatedProducts(product);
  const quoteHref = `${routes.requestQuote}?product=${product.slug}`;

  const specs = [
    { label: "Generic name", value: product.genericName },
    { label: "Strength", value: product.strength },
    { label: "Dosage form", value: product.dosageForm },
    { label: "Therapeutic category", value: product.therapeuticCategory },
    { label: "Portfolio category", value: productCategories[product.category].label },
  ];

  return (
    <>
      <section className="border-b border-line bg-gradient-to-b from-mist/70 via-surface to-white">
        <Container className="py-10 sm:py-14">
          <Breadcrumbs
            items={[
              { label: "Home", href: routes.home },
              { label: "Products", href: routes.products },
              { label: product.name },
            ]}
          />

          <div className="mt-8 grid gap-10 lg:grid-cols-12 lg:gap-14">
            <div className="lg:col-span-5">
              <Reveal onMount>
                <div className="relative aspect-[4/3] overflow-hidden rounded-3xl shadow-[var(--shadow-float)]">
                  <Image
                    src={image}
                    alt={`Illustrative image for ${productCategories[product.category].label.toLowerCase()}`}
                    fill
                    priority
                    placeholder="blur"
                    sizes="(min-width: 1024px) 460px, 100vw"
                    className="object-cover"
                  />
                  <span className="absolute left-4 top-4 inline-flex items-center gap-2 rounded-full bg-white/95 px-3 py-1.5 text-xs font-semibold text-brand-900 shadow-sm">
                    <Icon className="h-3.5 w-3.5 text-accent-600" aria-hidden="true" />
                    {product.dosageForm}
                  </span>
                  <span className="absolute bottom-4 left-4 rounded-full bg-brand-950/75 px-3 py-1 text-[0.6875rem] font-medium text-white">
                    Illustrative image
                  </span>
                </div>
              </Reveal>
            </div>

            <div className="lg:col-span-7">
              <Reveal onMount delay={0.05}>
                <span className="inline-flex items-center gap-1.5 rounded-full border border-accent-500/30 bg-accent-100/70 px-3 py-1 text-xs font-semibold text-accent-700">
                  Demonstration listing
                </span>
                <h1 className="mt-4 text-balance text-4xl font-extrabold leading-tight tracking-tight text-brand-900 sm:text-5xl">
                  {product.name}
                </h1>
                <p className="mt-2 text-xl font-semibold text-accent-600">{product.strength}</p>
                <p className="mt-5 max-w-2xl text-pretty text-lg leading-relaxed text-muted">{product.description}</p>
              </Reveal>

              <Reveal onMount delay={0.1}>
                <dl className="mt-8 grid gap-px overflow-hidden rounded-2xl border border-line bg-line sm:grid-cols-2">
                  {specs.map((spec, index) => (
                    <div
                      key={spec.label}
                      className={`bg-white px-5 py-4 ${
                        index === specs.length - 1 && specs.length % 2 === 1 ? "sm:col-span-2" : ""
                      }`}
                    >
                      <dt className="text-xs font-semibold uppercase tracking-wider text-muted">{spec.label}</dt>
                      <dd className="mt-1 font-medium text-ink">{spec.value}</dd>
                    </div>
                  ))}
                </dl>
              </Reveal>

              <Reveal onMount delay={0.15}>
                <div className="mt-8 flex flex-col gap-3 sm:flex-row">
                  <ButtonLink href={quoteHref} size="lg" icon={<ArrowRight className="h-4 w-4" />}>
                    Request a Quote
                  </ButtonLink>
                  <ButtonLink href={routes.products} size="lg" variant="secondary">
                    <ArrowLeft className="h-4 w-4" aria-hidden="true" />
                    Back to products
                  </ButtonLink>
                </div>
              </Reveal>
            </div>
          </div>
        </Container>
      </section>

      <section aria-label="Product information" className="bg-white py-14 sm:py-20">
        <Container className="grid gap-8 lg:grid-cols-12">
          <div className="space-y-8 lg:col-span-7">
            <Reveal>
              <article aria-labelledby="packaging-title" className="rounded-3xl border border-line bg-white p-6 shadow-[var(--shadow-card)] sm:p-8">
                <h2 id="packaging-title" className="flex items-center gap-2 text-xl font-bold text-brand-900">
                  <Package className="h-5 w-5 text-accent-600" aria-hidden="true" />
                  Packaging information
                </h2>
                <p className="mt-4 leading-relaxed text-ink">{product.packaging}</p>
                <p className="mt-4 flex items-start gap-2 text-sm leading-relaxed text-muted">
                  <Thermometer className="mt-0.5 h-4 w-4 shrink-0 text-accent-600" aria-hidden="true" />
                  {product.storage}
                </p>
                <p className="mt-4 text-sm text-muted">
                  Pack sizes and labelling can be discussed to suit destination-market requirements.
                </p>
              </article>
            </Reveal>

            <Reveal>
              <article aria-labelledby="documents-title" className="rounded-3xl border border-line bg-white p-6 shadow-[var(--shadow-card)] sm:p-8">
                <h2 id="documents-title" className="text-xl font-bold text-brand-900">
                  Available documentation indicators
                </h2>
                <p className="mt-2 text-sm leading-relaxed text-muted">
                  Indicative only. Documents are supplied on request and depend on the manufacturer and destination
                  market.
                </p>
                <ul className="mt-6 divide-y divide-line">
                  {DOCUMENT_ORDER.map((key) => {
                    const indicated = product.documentation.includes(key);
                    return (
                      <li key={key} className="flex items-start justify-between gap-4 py-3.5">
                        <span className="flex gap-3">
                          {indicated ? (
                            <CircleCheck className="mt-0.5 h-5 w-5 shrink-0 text-accent-600" aria-hidden="true" />
                          ) : (
                            <CircleMinus className="mt-0.5 h-5 w-5 shrink-0 text-muted/60" aria-hidden="true" />
                          )}
                          <span>
                            <span className={`block font-medium ${indicated ? "text-ink" : "text-muted"}`}>
                              {documentTypes[key].label}
                            </span>
                            <span className="mt-0.5 block text-sm text-muted">{documentTypes[key].description}</span>
                          </span>
                        </span>
                        <span
                          className={`shrink-0 rounded-full px-2.5 py-1 text-xs font-semibold ${
                            indicated ? "bg-accent-100 text-accent-700" : "bg-surface text-muted"
                          }`}
                        >
                          {indicated ? "On request" : "Not indicated"}
                        </span>
                      </li>
                    );
                  })}
                </ul>
              </article>
            </Reveal>
          </div>

          <aside className="lg:col-span-5" aria-label="Commercial information">
            <Reveal className="lg:sticky lg:top-[calc(var(--header-height)+1.5rem)]">
              <div className="rounded-3xl bg-brand-900 p-6 text-white sm:p-8">
                <Lock className="h-6 w-6 text-accent-300" aria-hidden="true" />
                <h2 className="mt-4 text-xl font-bold">Commercial details are shared privately</h2>
                <p className="mt-3 text-sm leading-relaxed text-white/75">
                  Pricing, batch availability, lead times and manufacturer details are not published. They are shared
                  directly with verified buyers in response to a quote request.
                </p>
                <ButtonLink href={quoteHref} size="lg" className="mt-6 w-full" icon={<ArrowRight className="h-4 w-4" />}>
                  Request a Quote
                </ButtonLink>
              </div>
              <Notice tone="demo" className="mt-6">
                {DEMO_DATA_NOTICE}
              </Notice>
            </Reveal>
          </aside>
        </Container>
      </section>

      {related.length > 0 ? (
        <section aria-labelledby="related-title" className="bg-surface py-16 sm:py-20">
          <Container>
            <div className="flex flex-wrap items-end justify-between gap-4">
              <div>
                <p className="text-xs font-semibold uppercase tracking-[0.16em] text-accent-600">Related listings</p>
                <h2 id="related-title" className="mt-2 text-2xl font-bold text-brand-900 sm:text-3xl">
                  You may also be interested in
                </h2>
              </div>
              <Link
                href={routes.products}
                className="inline-flex items-center gap-1.5 font-semibold text-accent-600 transition-colors hover:text-accent-700"
              >
                View all products
                <ArrowRight className="h-4 w-4" aria-hidden="true" />
              </Link>
            </div>
            <ul className="mt-8 grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
              {related.map((item) => (
                <li key={item.slug}>
                  <ProductCard product={item} />
                </li>
              ))}
            </ul>
          </Container>
        </section>
      ) : null}
    </>
  );
}
