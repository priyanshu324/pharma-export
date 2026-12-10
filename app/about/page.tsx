import Image from "next/image";
import {
  ClipboardCheck,
  Eye,
  FileText,
  Globe,
  Handshake,
  MessageSquare,
  PackageCheck,
  Plane,
  ScanSearch,
  Ship,
  ShieldCheck,
  Target,
  Users,
} from "lucide-react";

import aboutHero from "@/public/images/about-pharmaceutical-production-team.jpg";
import machinery from "@/public/images/about-manufacturing-machinery.jpg";
import terminal from "@/public/images/export-container-terminal-aerial.jpg";
import airFreight from "@/public/images/export-air-freight.jpg";
import { pageMetadata } from "@/lib/seo";
import { brand, routes } from "@/lib/site";
import { PageHero } from "@/components/layout/PageHero";
import { CTABand } from "@/components/shared/CTABand";
import { FeatureGrid } from "@/components/shared/FeatureGrid";
import { ProcessSteps } from "@/components/shared/ProcessSteps";
import { Container } from "@/components/ui/Container";
import { Reveal } from "@/components/ui/Reveal";
import { SectionHeading } from "@/components/ui/SectionHeading";

export const metadata = pageMetadata({
  title: "About Us",
  description:
    "An India-based pharmaceutical merchant exporter connecting verified Indian manufacturers with international B2B buyers through structured sourcing and export support.",
  path: routes.about,
});

const businessModel = [
  {
    title: "Understand the requirement",
    description: "We review the buyer's product list, strengths, quantities, destination and documentation needs.",
  },
  {
    title: "Source from verified manufacturers",
    description: "We identify suitable Indian manufacturers and check their credentials before any order is placed.",
  },
  {
    title: "Review quality and documents",
    description: "Batch documents, specifications and packaging details are checked against the buyer's requirements.",
  },
  {
    title: "Coordinate the export",
    description: "We organise export documentation and freight so the consignment reaches the buyer as agreed.",
  },
];

const sourcingPoints = [
  "Manufacturer credentials, licences and GMP status are reviewed before engagement.",
  "Product specifications and pack formats are matched to each buyer's requirements.",
  "Batch-level documents such as Certificates of Analysis are requested for every supply.",
  "Destination-market registration needs are considered before a product is offered.",
];

const exportPoints = [
  { icon: FileText, title: "Export documentation", text: "Commercial invoices, packing lists, certificates of origin and product documents prepared together." },
  { icon: Ship, title: "Sea freight coordination", text: "Containerised shipments for planned, larger-volume orders." },
  { icon: Plane, title: "Air freight coordination", text: "Faster consignments for urgent or temperature-sensitive products." },
  { icon: PackageCheck, title: "Pre-shipment checks", text: "Labelling, packaging and quantities checked against the order before dispatch." },
];

const reasons = [
  { title: "Verified sourcing", description: "We work only with manufacturers whose credentials we have reviewed.", icon: ShieldCheck },
  { title: "Transparent communication", description: "Clear updates from first enquiry through to delivery, without hidden steps.", icon: MessageSquare },
  { title: "Documentation-led process", description: "Documents are prepared alongside the order, not as an afterthought.", icon: ClipboardCheck },
  { title: "Focused markets", description: "A deliberate initial focus on Nepal and Kenya so we can serve buyers well.", icon: Globe },
  { title: "Single point of contact", description: "One team coordinates sourcing, documents and logistics for each enquiry.", icon: Users },
  { title: "Long-term partnerships", description: "We aim for consistent, repeatable supply relationships rather than one-off trades.", icon: Handshake },
];

export default function AboutPage() {
  return (
    <>
      <PageHero
        eyebrow="About Us"
        title="A Reliable Partner in Pharmaceutical Exports"
        description={`${brand.name} is an India-based pharmaceutical merchant exporter. We connect verified Indian manufacturers with international B2B buyers through structured sourcing, transparent communication and quality-focused export operations.`}
        breadcrumbs={[{ label: "Home", href: routes.home }, { label: "About Us" }]}
        image={aboutHero}
        imageAlt="Pharmaceutical production staff in protective clothing inspecting tablets on a manufacturing line"
      />

      {/* Company introduction */}
      <section aria-labelledby="intro-title" className="bg-white py-20 sm:py-24">
        <Container className="grid gap-12 lg:grid-cols-12 lg:gap-16">
          <Reveal className="lg:col-span-5">
            <SectionHeading
              id="intro-title"
              align="left"
              eyebrow="Who we are"
              title="Built to make international pharmaceutical sourcing simpler"
            />
          </Reveal>
          <Reveal delay={0.08} className="space-y-5 text-pretty text-base leading-relaxed text-muted sm:text-lg lg:col-span-7">
            <p>
              India is one of the world&apos;s largest producers of generic medicines. For buyers abroad, the challenge
              is rarely availability — it is finding the right manufacturer, confirming quality and getting complete,
              consistent documentation for every shipment.
            </p>
            <p>
              We exist to close that gap. As a merchant exporter, we do not manufacture. Instead, we source from
              manufacturers we have verified, review quality documents for each supply and coordinate the export
              process end to end, so buyers deal with one accountable partner.
            </p>
            <p>
              We are starting with a focused set of markets — Nepal and Kenya — and building our processes carefully
              before expanding further.
            </p>
          </Reveal>
        </Container>
      </section>

      {/* Business model */}
      <section aria-labelledby="model-title" className="bg-surface py-20 sm:py-24">
        <Container>
          <Reveal>
            <SectionHeading
              id="model-title"
              eyebrow="Business model"
              title="How a merchant export works with us"
              description="We take responsibility for sourcing, quality documentation and export coordination, from the first enquiry to delivery."
            />
          </Reveal>
          <div className="mt-14">
            <ProcessSteps steps={businessModel} />
          </div>
        </Container>
      </section>

      {/* Mission and vision */}
      <section aria-labelledby="mission-title" className="bg-white py-20 sm:py-24">
        <Container>
          <h2 id="mission-title" className="sr-only">
            Mission and vision
          </h2>
          <div className="grid gap-6 md:grid-cols-2">
            <Reveal className="h-full">
              <article className="h-full rounded-3xl bg-brand-900 p-8 text-white sm:p-10">
                <Target className="h-8 w-8 text-accent-300" aria-hidden="true" />
                <h3 className="mt-6 text-sm font-semibold uppercase tracking-[0.16em] text-accent-300">Our mission</h3>
                <p className="mt-3 text-balance text-2xl font-bold leading-snug sm:text-3xl">
                  To give international buyers dependable access to quality Indian pharmaceutical formulations, supported
                  by clear documentation and honest communication.
                </p>
              </article>
            </Reveal>
            <Reveal delay={0.08} className="h-full">
              <article className="h-full rounded-3xl border border-line bg-mist p-8 sm:p-10">
                <Eye className="h-8 w-8 text-accent-600" aria-hidden="true" />
                <h3 className="mt-6 text-sm font-semibold uppercase tracking-[0.16em] text-accent-600">Our vision</h3>
                <p className="mt-3 text-balance text-2xl font-bold leading-snug text-brand-900 sm:text-3xl">
                  {brand.tagline}
                </p>
              </article>
            </Reveal>
          </div>
        </Container>
      </section>

      {/* Sourcing approach */}
      <section aria-labelledby="sourcing-title" className="bg-surface py-20 sm:py-24">
        <Container className="grid items-center gap-12 lg:grid-cols-2 lg:gap-16">
          <Reveal>
            <div className="relative aspect-[16/10] overflow-hidden rounded-3xl shadow-[var(--shadow-card-hover)]">
              <Image
                src={machinery}
                alt="Modern pharmaceutical manufacturing machinery in a clean production facility"
                fill
                placeholder="blur"
                sizes="(min-width: 1024px) 560px, 100vw"
                className="object-cover"
              />
            </div>
          </Reveal>
          <div>
            <Reveal>
              <SectionHeading
                id="sourcing-title"
                align="left"
                eyebrow="Sourcing approach"
                title="Verified manufacturers, matched to your requirements"
                description="Every product we offer starts with the manufacturer. We review who makes it, how it is made and what documents support it."
              />
            </Reveal>
            <ul className="mt-8 space-y-4">
              {sourcingPoints.map((point, index) => (
                <li key={point}>
                  <Reveal delay={0.05 * index} className="flex gap-3">
                    <ScanSearch className="mt-0.5 h-5 w-5 shrink-0 text-accent-600" aria-hidden="true" />
                    <span className="leading-relaxed text-ink">{point}</span>
                  </Reveal>
                </li>
              ))}
            </ul>
          </div>
        </Container>
      </section>

      {/* International export operations */}
      <section aria-labelledby="export-title" className="bg-white py-20 sm:py-24">
        <Container>
          <Reveal>
            <SectionHeading
              id="export-title"
              eyebrow="International export operations"
              title="From the manufacturer's dispatch bay to the buyer's warehouse"
              description="We coordinate the documents, freight and checks that an international pharmaceutical shipment needs."
            />
          </Reveal>
          <div className="mt-14 grid gap-8 lg:grid-cols-12">
            <Reveal className="grid gap-4 sm:grid-cols-2 lg:col-span-5 lg:grid-cols-1">
              <div className="relative aspect-[16/10] overflow-hidden rounded-3xl">
                <Image
                  src={terminal}
                  alt="Aerial view of stacked shipping containers at a port terminal"
                  fill
                  placeholder="blur"
                  sizes="(min-width: 1024px) 480px, 50vw"
                  className="object-cover"
                />
              </div>
              <div className="relative aspect-[16/10] overflow-hidden rounded-3xl">
                <Image
                  src={airFreight}
                  alt="Cargo aircraft in flight against a cloudy sky"
                  fill
                  placeholder="blur"
                  sizes="(min-width: 1024px) 480px, 50vw"
                  className="object-cover"
                />
              </div>
            </Reveal>
            <ul className="grid gap-5 sm:grid-cols-2 lg:col-span-7">
              {exportPoints.map(({ icon: Icon, title, text }, index) => (
                <li key={title}>
                  <Reveal delay={0.06 * index} className="h-full">
                    <div className="h-full rounded-2xl border border-line bg-white p-6 shadow-[var(--shadow-card)]">
                      <span className="flex h-11 w-11 items-center justify-center rounded-xl bg-mist text-brand-800">
                        <Icon className="h-5 w-5" aria-hidden="true" />
                      </span>
                      <h3 className="mt-4 font-semibold text-brand-900">{title}</h3>
                      <p className="mt-2 text-[0.9375rem] leading-relaxed text-muted">{text}</p>
                    </div>
                  </Reveal>
                </li>
              ))}
            </ul>
          </div>
        </Container>
      </section>

      {/* Why choose us */}
      <section aria-labelledby="why-title" className="bg-surface py-20 sm:py-24">
        <Container>
          <Reveal>
            <SectionHeading
              id="why-title"
              eyebrow="Why choose us"
              title="What working with us looks like"
              description="Principles we hold ourselves to on every enquiry."
            />
          </Reveal>
          <div className="mt-14">
            <FeatureGrid items={reasons} />
          </div>
        </Container>
      </section>

      <CTABand className="bg-white" />
    </>
  );
}
