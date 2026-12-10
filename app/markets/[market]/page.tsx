import Image from "next/image";
import Link from "next/link";
import { notFound } from "next/navigation";
import type { Metadata } from "next";
import { Suspense } from "react";
import {
  ArrowRight,
  Building,
  CircleCheck,
  Landmark,
  Plane,
  Route,
  Ship,
  Truck,
  type LucideIcon,
} from "lucide-react";

import { getMarketBySlug, markets } from "@/lib/markets";
import { pageMetadata } from "@/lib/seo";
import { brand, routes } from "@/lib/site";
import { PageHero } from "@/components/layout/PageHero";
import { PageSkeleton } from "@/components/layout/PageSkeleton";
import { CTABand } from "@/components/shared/CTABand";
import { ButtonLink } from "@/components/ui/Button";
import { Container } from "@/components/ui/Container";
import { Notice } from "@/components/ui/Notice";
import { Reveal } from "@/components/ui/Reveal";
import { SectionHeading } from "@/components/ui/SectionHeading";

export function generateStaticParams() {
  return markets.map((market) => ({ market: market.slug }));
}

export async function generateMetadata({ params }: PageProps<"/markets/[market]">): Promise<Metadata> {
  const { market: slug } = await params;
  const market = getMarketBySlug(slug);
  if (!market) return { title: "Market not found" };
  return pageMetadata({
    title: `${market.name} Market`,
    description: market.summary,
    path: `${routes.markets}/${market.slug}`,
  });
}

const logisticsIcons: Record<string, LucideIcon> = {
  "Sea freight": Ship,
  "Air freight": Plane,
  "Overland freight": Truck,
};

/** URL-dependent content renders inside Suspense (Next.js instant navigation). */
export default function MarketPage({ params }: PageProps<"/markets/[market]">) {
  return (
    <Suspense fallback={<PageSkeleton label="Loading market…" />}>
      <MarketDetail params={params} />
    </Suspense>
  );
}

async function MarketDetail({ params }: Pick<PageProps<"/markets/[market]">, "params">) {
  const { market: slug } = await params;
  const market = getMarketBySlug(slug);
  if (!market) notFound();

  const otherMarkets = markets.filter((m) => m.slug !== market.slug);

  return (
    <>
      <PageHero
        eyebrow={`${market.region} · Initial target market`}
        title={
          <span className="inline-flex flex-wrap items-center gap-x-4 gap-y-2">
            <Image
              src={market.flag}
              alt={`Flag of ${market.name}`}
              width={Math.round(42 * market.flagRatio)}
              height={42}
              className="h-[42px] w-auto object-contain"
            />
            {market.name}
          </span>
        }
        description={market.summary}
        breadcrumbs={[
          { label: "Home", href: routes.home },
          { label: "Markets", href: routes.markets },
          { label: market.name },
        ]}
        image={market.heroImage}
        imageAlt={market.heroImageAlt}
      >
        <ButtonLink
          href={`${routes.requestQuote}?country=${market.slug}`}
          size="lg"
          icon={<ArrowRight className="h-4 w-4" />}
        >
          Discuss supply to {market.name}
        </ButtonLink>
      </PageHero>

      {/* Intended focus */}
      <section aria-labelledby="focus-title" className="bg-white py-20 sm:py-24">
        <Container className="grid gap-12 lg:grid-cols-12 lg:gap-16">
          <div className="lg:col-span-5">
            <Reveal>
              <SectionHeading
                id="focus-title"
                align="left"
                eyebrow="Our intended focus"
                title={`What we aim to offer buyers in ${market.name}`}
              />
            </Reveal>
            <Reveal delay={0.06}>
              <p className="mt-5 text-pretty leading-relaxed text-muted">{market.intro}</p>
            </Reveal>
          </div>
          <div className="space-y-8 lg:col-span-7">
            <Reveal>
              <ul className="space-y-4">
                {market.focus.map((item) => (
                  <li key={item} className="flex gap-3 rounded-2xl border border-line bg-white p-5 shadow-[var(--shadow-card)]">
                    <CircleCheck className="mt-0.5 h-5 w-5 shrink-0 text-accent-600" aria-hidden="true" />
                    <span className="leading-relaxed text-ink">{item}</span>
                  </li>
                ))}
              </ul>
            </Reveal>
            <Reveal delay={0.06}>
              <div className="rounded-2xl bg-mist p-6">
                <h3 className="flex items-center gap-2 font-semibold text-brand-900">
                  <Building className="h-5 w-5 text-accent-600" aria-hidden="true" />
                  Buyers we intend to support
                </h3>
                <ul className="mt-4 flex flex-wrap gap-2">
                  {market.buyerTypes.map((type) => (
                    <li key={type} className="rounded-full border border-brand-800/10 bg-white px-3 py-1.5 text-sm font-medium text-brand-800">
                      {type}
                    </li>
                  ))}
                </ul>
              </div>
            </Reveal>
          </div>
        </Container>
      </section>

      {/* Regulatory context + logistics */}
      <section aria-labelledby="regulatory-title" className="bg-surface py-20 sm:py-24">
        <Container className="grid gap-8 lg:grid-cols-2">
          <Reveal className="h-full">
            <article className="h-full rounded-3xl border border-line bg-white p-8 shadow-[var(--shadow-card)]">
              <Landmark className="h-7 w-7 text-accent-600" aria-hidden="true" />
              <p className="mt-5 text-xs font-semibold uppercase tracking-[0.16em] text-accent-600">Regulatory context</p>
              <h2 id="regulatory-title" className="mt-2 text-2xl font-bold text-brand-900">
                {market.regulator.name}
              </h2>
              <p className="mt-4 leading-relaxed text-muted">{market.regulator.note}</p>
            </article>
          </Reveal>
          <Reveal delay={0.08} className="h-full">
            <article aria-labelledby="logistics-title" className="h-full rounded-3xl border border-line bg-white p-8 shadow-[var(--shadow-card)]">
              <Route className="h-7 w-7 text-accent-600" aria-hidden="true" />
              <p className="mt-5 text-xs font-semibold uppercase tracking-[0.16em] text-accent-600">Logistics</p>
              <h2 id="logistics-title" className="mt-2 text-2xl font-bold text-brand-900">
                Typical shipping routes
              </h2>
              <ul className="mt-5 space-y-4">
                {market.logistics.map((item) => {
                  const Icon = logisticsIcons[item.mode] ?? Ship;
                  return (
                    <li key={item.mode} className="flex gap-4">
                      <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-mist text-brand-800">
                        <Icon className="h-5 w-5" aria-hidden="true" />
                      </span>
                      <span>
                        <span className="block font-semibold text-brand-900">{item.mode}</span>
                        <span className="mt-0.5 block text-sm leading-relaxed text-muted">{item.detail}</span>
                      </span>
                    </li>
                  );
                })}
              </ul>
            </article>
          </Reveal>
        </Container>
        <Container>
          <Notice className="mt-10">
            {market.name} is an initial target market. {brand.name} does not currently claim a local office, appointed
            distributor, product registration or regulatory approval in {market.name}.
          </Notice>
        </Container>
      </section>

      {/* Other markets */}
      {otherMarkets.length > 0 ? (
        <section aria-labelledby="other-markets-title" className="bg-white py-16">
          <Container className="flex flex-col items-start justify-between gap-4 rounded-3xl border border-line bg-mist/60 p-8 sm:flex-row sm:items-center">
            <div>
              <h2 id="other-markets-title" className="text-xl font-bold text-brand-900">
                Explore our other initial market
              </h2>
              <p className="mt-1 text-muted">See our focus for {otherMarkets.map((m) => m.name).join(" and ")}.</p>
            </div>
            <div className="flex flex-wrap gap-3">
              {otherMarkets.map((m) => (
                <Link
                  key={m.slug}
                  href={`${routes.markets}/${m.slug}`}
                  className="inline-flex h-11 items-center gap-2 rounded-xl border border-brand-800/25 bg-white px-5 font-semibold text-brand-800 transition-colors hover:border-brand-800 hover:bg-brand-50"
                >
                  <Image src={m.flag} alt="" width={20} height={15} className="h-[15px] w-5 object-contain" />
                  {m.name}
                  <ArrowRight className="h-4 w-4" aria-hidden="true" />
                </Link>
              ))}
            </div>
          </Container>
        </section>
      ) : null}

      <CTABand
        title={`Planning pharmaceutical supply to ${market.name}?`}
        description="Share your product list, quantities and documentation needs, and we will review how we can support your sourcing."
        primary={{ label: "Request a Quote", href: `${routes.requestQuote}?country=${market.slug}` }}
      />
    </>
  );
}
