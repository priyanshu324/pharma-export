import Link from "next/link";
import { CheckCircle2, CircleSlash, Factory } from "lucide-react";

import type { PortalProduct } from "@/lib/auth/types";
import { categoryLabel } from "@/lib/portal/labels";

/** Catalogue card. The whole card is one link (stretched); badges are text, not colour alone. */
export function ProductTile({ product }: { product: PortalProduct }) {
  const eligible = product.eligible_for_you;
  return (
    <article className="group relative flex h-full flex-col rounded-2xl border border-line bg-white p-5 shadow-[var(--shadow-card)] transition-shadow hover:shadow-[var(--shadow-card-hover)] focus-within:ring-4 focus-within:ring-accent-500/20">
      <div className="flex items-start justify-between gap-3">
        <span className="rounded-full bg-mist px-2.5 py-0.5 text-xs font-semibold text-brand-800">{categoryLabel(product.category)}</span>
        {product.is_demo ? <span className="text-xs font-semibold uppercase tracking-wider text-accent-700">Demo</span> : null}
      </div>
      <h3 className="mt-3 text-lg font-bold leading-snug text-brand-900">
        <Link href={`/portal/products/${product.id}`} className="after:absolute after:inset-0 after:rounded-2xl focus:outline-none">
          {product.name} <span className="font-semibold text-muted">{product.strength}</span>
        </Link>
      </h3>
      <p className="text-sm text-muted">{product.generic_name}</p>
      <dl className="mt-4 grid grid-cols-2 gap-x-4 gap-y-2 text-sm">
        <div>
          <dt className="text-xs font-semibold uppercase tracking-wider text-muted">Dosage form</dt>
          <dd className="text-ink">{product.dosage_form}</dd>
        </div>
        <div>
          <dt className="text-xs font-semibold uppercase tracking-wider text-muted">Markets</dt>
          <dd className="text-ink">{product.eligible_countries.join(", ")}</dd>
        </div>
        <div className="col-span-2">
          <dt className="text-xs font-semibold uppercase tracking-wider text-muted">Therapeutic category</dt>
          <dd className="text-ink">{product.therapeutic_category}</dd>
        </div>
      </dl>
      <p className="mt-3 flex items-center gap-1.5 text-sm text-muted">
        <Factory className="h-4 w-4 shrink-0" aria-hidden="true" />
        {product.manufacturer ? product.manufacturer.name : "Manufacturer disclosed on request"}
      </p>
      <div className="mt-auto pt-4">
        {eligible === false ? (
          <p className="flex items-center gap-1.5 text-sm font-medium text-amber-900">
            <CircleSlash className="h-4 w-4 shrink-0" aria-hidden="true" /> Not offered for your market
          </p>
        ) : product.batches_available ? (
          <p className="flex items-center gap-1.5 text-sm font-medium text-emerald-800">
            <CheckCircle2 className="h-4 w-4 shrink-0" aria-hidden="true" /> Batches available
          </p>
        ) : (
          <p className="text-sm font-medium text-muted">No released batches at the moment</p>
        )}
      </div>
    </article>
  );
}
