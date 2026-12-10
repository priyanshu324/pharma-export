import Link from "next/link";
import { ArrowRight, Droplets, Package, Pill, Syringe, Tablets, type LucideIcon } from "lucide-react";

import type { DosageForm, Product } from "@/lib/products";
import { routes } from "@/lib/site";

export const dosageFormIcons: Record<DosageForm, LucideIcon> = {
  Tablet: Tablets,
  Capsule: Pill,
  "Oral liquid": Droplets,
  "Oral powder": Package,
  Injection: Syringe,
};

/** Catalogue card. The product name link stretches over the whole card. */
export function ProductCard({ product }: { product: Product }) {
  const Icon = dosageFormIcons[product.dosageForm];
  return (
    <article className="group relative flex h-full flex-col rounded-2xl border border-line bg-white p-6 shadow-[var(--shadow-card)] transition-[transform,box-shadow,border-color] duration-300 ease-out focus-within:border-accent-300 hover:-translate-y-1 hover:border-accent-300 hover:shadow-[var(--shadow-card-hover)] motion-reduce:hover:translate-y-0">
      <div className="flex items-start justify-between gap-3">
        <span className="flex h-12 w-12 shrink-0 items-center justify-center rounded-xl bg-mist text-brand-800 transition-colors duration-300 group-hover:bg-brand-800 group-hover:text-white">
          <Icon className="h-6 w-6" strokeWidth={1.75} aria-hidden="true" />
        </span>
        <span
          className={`rounded-full px-2.5 py-1 text-[0.6875rem] font-semibold ${
            product.category === "specialized" ? "bg-brand-50 text-brand-800" : "bg-accent-100 text-accent-700"
          }`}
        >
          {product.category === "specialized" ? "Specialized" : "General"}
        </span>
      </div>

      <h3 className="mt-5 text-lg font-semibold leading-snug text-brand-900">
        <Link
          href={`${routes.products}/${product.slug}`}
          className="after:absolute after:inset-0 after:rounded-2xl focus:outline-none focus-visible:after:outline focus-visible:after:outline-2 focus-visible:after:outline-offset-2 focus-visible:after:outline-accent-500"
        >
          {product.name}
        </Link>
      </h3>
      <p className="mt-1 text-sm text-muted">{product.genericName}</p>

      <dl className="mt-5 grid grid-cols-2 gap-x-4 gap-y-3 border-t border-line pt-4 text-sm">
        <div>
          <dt className="text-xs font-medium uppercase tracking-wider text-muted">Strength</dt>
          <dd className="mt-0.5 font-medium text-ink">{product.strength}</dd>
        </div>
        <div>
          <dt className="text-xs font-medium uppercase tracking-wider text-muted">Dosage form</dt>
          <dd className="mt-0.5 font-medium text-ink">{product.dosageForm}</dd>
        </div>
        <div className="col-span-2">
          <dt className="text-xs font-medium uppercase tracking-wider text-muted">Therapeutic category</dt>
          <dd className="mt-0.5 font-medium text-ink">{product.therapeuticCategory}</dd>
        </div>
      </dl>

      <p className="mt-auto inline-flex items-center gap-2 pt-6 text-sm font-semibold text-accent-600" aria-hidden="true">
        View details
        <ArrowRight className="h-4 w-4 transition-transform duration-200 group-hover:translate-x-1" />
      </p>
    </article>
  );
}
