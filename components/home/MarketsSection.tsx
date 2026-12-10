import { MapPin } from "lucide-react";

import { markets } from "@/lib/markets";
import { MarketCard } from "@/components/markets/MarketCard";
import { Container } from "@/components/ui/Container";
import { Reveal } from "@/components/ui/Reveal";
import { SectionHeading } from "@/components/ui/SectionHeading";

export function MarketsSection() {
  return (
    <section
      id="markets"
      aria-labelledby="markets-title"
      className="relative overflow-hidden bg-gradient-to-b from-mist/80 to-surface py-20 sm:py-24 lg:py-28"
    >
      <div
        className="bg-dot-grid pointer-events-none absolute inset-0 opacity-70 [mask-image:radial-gradient(ellipse_at_top,black_15%,transparent_70%)]"
        aria-hidden="true"
      />
      <Container className="relative">
        <Reveal>
          <SectionHeading
            id="markets-title"
            eyebrow="Global Markets"
            title={
              <>
                Connecting Indian Pharmaceutical Supply to{" "}
                <span className="text-accent-600">Global Markets</span>
              </>
            }
            description="We are beginning with focused international B2B supply to two initial markets, with India as our sourcing base."
          />
        </Reveal>

        <Reveal delay={0.08}>
          <p className="mx-auto mt-8 flex w-fit flex-wrap items-center justify-center gap-x-3 gap-y-2 rounded-full border border-line bg-white px-5 py-2.5 text-sm text-muted shadow-sm">
            <span className="inline-flex items-center gap-1.5 font-semibold text-brand-900">
              <MapPin className="h-4 w-4 text-accent-600" aria-hidden="true" />
              India
            </span>
            <span aria-hidden="true" className="h-px w-8 border-t border-dashed border-brand-800/40" />
            <span>
              <span className="sr-only">supplying </span>
              <span className="font-semibold text-brand-900">Nepal</span> &amp;{" "}
              <span className="font-semibold text-brand-900">Kenya</span>
            </span>
          </p>
        </Reveal>

        <div className="mt-12 grid gap-6 md:grid-cols-2 lg:gap-8">
          {markets.map((market, i) => (
            <Reveal key={market.slug} delay={i * 0.1} className="h-full">
              <MarketCard market={market} />
            </Reveal>
          ))}
        </div>

        <p className="mx-auto mt-10 max-w-2xl text-center text-sm leading-relaxed text-muted">
          Nepal and Kenya are our initial target markets. Supply of any specific product is subject
          to the applicable regulatory requirements of the destination country.
        </p>
      </Container>
    </section>
  );
}
