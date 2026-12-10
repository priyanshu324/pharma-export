import Image from "next/image";
import Link from "next/link";
import { ArrowRight } from "lucide-react";

import type { Market } from "@/lib/markets";
import { routes } from "@/lib/site";

const focusTags = ["B2B pharmaceutical supply", "Export documentation support"];

/** Market preview card used on the homepage and the /markets overview. */
export function MarketCard({ market }: { market: Market }) {
  return (
    <article className="group flex h-full flex-col overflow-hidden rounded-3xl border border-line bg-white shadow-[var(--shadow-card)] transition-[box-shadow,border-color] duration-300 hover:border-accent-300 hover:shadow-[var(--shadow-card-hover)]">
      <div className="relative aspect-[16/9] overflow-hidden">
        <Image
          src={market.cardImage}
          alt={market.cardImageAlt}
          fill
          placeholder="blur"
          sizes="(min-width: 1280px) 600px, (min-width: 768px) 50vw, 100vw"
          className="object-cover transition-transform duration-700 ease-out group-hover:scale-[1.04] motion-reduce:transition-none motion-reduce:group-hover:scale-100"
        />
        <div className="absolute inset-0 bg-gradient-to-t from-brand-950/75 via-brand-950/10 to-transparent" aria-hidden="true" />
        <span className="absolute right-4 top-4 rounded-full bg-white/95 px-3 py-1 text-[0.6875rem] font-semibold uppercase tracking-[0.12em] text-brand-900">
          Initial target market
        </span>
        <div className="absolute bottom-5 left-5 flex items-center gap-3">
          <Image
            src={market.flag}
            alt={`Flag of ${market.name}`}
            width={40}
            height={30}
            className="h-[30px] w-10 rounded-[3px] bg-white/90 object-contain p-0.5 shadow-sm"
          />
          <div className="leading-tight text-white">
            <h3 className="text-2xl font-bold">{market.name}</h3>
            <p className="text-sm text-white/80">{market.region}</p>
          </div>
        </div>
      </div>

      <div className="flex flex-1 flex-col p-6 sm:p-8">
        <p className="text-pretty leading-relaxed text-muted">{market.summary}</p>
        <ul className="mt-5 flex flex-wrap gap-2">
          {focusTags.map((item) => (
            <li key={item} className="rounded-full border border-brand-800/10 bg-mist px-3 py-1 text-xs font-medium text-brand-800">
              {item}
            </li>
          ))}
        </ul>
        <div className="mt-auto pt-7">
          <Link
            href={`${routes.markets}/${market.slug}`}
            className="inline-flex items-center gap-2 font-semibold text-accent-600 transition-colors hover:text-accent-700"
          >
            Explore the {market.name} market
            <ArrowRight className="h-4 w-4 transition-transform duration-200 group-hover:translate-x-1" aria-hidden="true" />
          </Link>
        </div>
      </div>
    </article>
  );
}
