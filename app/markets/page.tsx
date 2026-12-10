import { FileText, Globe, Route, Users } from "lucide-react";

import terminal from "@/public/images/export-container-terminal-aerial.jpg";
import { markets } from "@/lib/markets";
import { pageMetadata } from "@/lib/seo";
import { brand, routes } from "@/lib/site";
import { PageHero } from "@/components/layout/PageHero";
import { MarketCard } from "@/components/markets/MarketCard";
import { CTABand } from "@/components/shared/CTABand";
import { FeatureGrid } from "@/components/shared/FeatureGrid";
import { Container } from "@/components/ui/Container";
import { Notice } from "@/components/ui/Notice";
import { Reveal } from "@/components/ui/Reveal";
import { SectionHeading } from "@/components/ui/SectionHeading";

export const metadata = pageMetadata({
  title: "Markets",
  description:
    "Our initial export-market focus: supplying Indian pharmaceutical formulations to B2B buyers in Nepal and Kenya.",
  path: routes.markets,
});

const approach = [
  { title: "Understand the regulator", description: "We start from the destination country's import and registration requirements.", icon: Globe },
  { title: "Serve licensed buyers", description: "Our focus is licensed importers, distributors and institutional procurement teams.", icon: Users },
  { title: "Prepare the documents", description: "Product, manufacturer and batch documents are organised for each market's needs.", icon: FileText },
  { title: "Plan the route", description: "Sea, air or overland freight is chosen to suit the product and timeline.", icon: Route },
];

export default function MarketsPage() {
  return (
    <>
      <PageHero
        eyebrow="Markets"
        title="Connecting Indian Pharmaceutical Supply to Global Markets"
        description="We are beginning with a deliberate focus on two initial markets — Nepal and Kenya — so we can build strong processes and serve buyers well before expanding further."
        breadcrumbs={[{ label: "Home", href: routes.home }, { label: "Markets" }]}
        image={terminal}
        imageAlt="Aerial view of stacked shipping containers at a port terminal"
      />

      <section aria-labelledby="markets-list-title" className="bg-white py-20 sm:py-24">
        <Container>
          <Reveal>
            <SectionHeading
              id="markets-list-title"
              eyebrow="Initial target markets"
              title="Where we are focusing first"
            />
          </Reveal>
          <div className="mt-12 grid gap-6 md:grid-cols-2 lg:gap-8">
            {markets.map((market, i) => (
              <Reveal key={market.slug} delay={i * 0.1} className="h-full">
                <MarketCard market={market} />
              </Reveal>
            ))}
          </div>
          <Notice className="mx-auto mt-10 max-w-3xl">
            Nepal and Kenya are initial target markets. {brand.name} does not currently claim local offices,
            appointed distributors, product registrations or regulatory approvals in either country.
          </Notice>
        </Container>
      </section>

      <section aria-labelledby="approach-title" className="bg-surface py-20 sm:py-24">
        <Container>
          <Reveal>
            <SectionHeading
              id="approach-title"
              eyebrow="Our market approach"
              title="How we approach every export market"
            />
          </Reveal>
          <div className="mt-14">
            <FeatureGrid items={approach} columns={4} />
          </div>
        </Container>
      </section>

      <CTABand
        className="bg-white"
        title="Sourcing for a market we have not listed?"
        description="Tell us your destination and requirements. We will let you know honestly whether we can support it."
      />
    </>
  );
}
