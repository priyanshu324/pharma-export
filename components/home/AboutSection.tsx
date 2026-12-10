import Image from "next/image";
import { ArrowRight, ClipboardCheck, Factory, Handshake, PackageCheck, type LucideIcon } from "lucide-react";

import aboutProduction from "@/public/images/about-pharmaceutical-production-team.jpg";
import aboutWarehouse from "@/public/images/about-pharmaceutical-warehouse-storage.jpg";
import { routes } from "@/lib/site";
import { ButtonLink } from "@/components/ui/Button";
import { Container } from "@/components/ui/Container";
import { Reveal } from "@/components/ui/Reveal";
import { SectionHeading } from "@/components/ui/SectionHeading";

type Pillar = { title: string; description: string; icon: LucideIcon };

const pillars: Pillar[] = [
  {
    title: "Structured sourcing",
    description: "Buyer requirements matched with verified manufacturers in India.",
    icon: ClipboardCheck,
  },
  {
    title: "Transparent communication",
    description: "Clear, timely updates from first enquiry through to dispatch.",
    icon: Handshake,
  },
  {
    title: "Quality-focused export operations",
    description: "Careful handling of export documentation and logistics coordination.",
    icon: PackageCheck,
  },
];

export function AboutSection() {
  return (
    <section id="about" aria-labelledby="about-title" className="bg-white py-20 sm:py-24 lg:py-28">
      <Container className="grid items-center gap-16 lg:grid-cols-2 lg:gap-20">
        <Reveal className="relative">
          <div className="relative mx-auto max-w-xl lg:mx-0">
            <div className="relative aspect-[4/3] overflow-hidden rounded-3xl shadow-[var(--shadow-card-hover)]">
              <Image
                src={aboutProduction}
                alt="Pharmaceutical production staff in protective clothing inspecting tablets on a manufacturing line"
                fill
                placeholder="blur"
                sizes="(min-width: 1024px) 576px, 100vw"
                className="object-cover"
              />
            </div>

            <div className="absolute -bottom-10 -right-3 hidden w-[42%] overflow-hidden rounded-2xl border-4 border-white shadow-[var(--shadow-float)] sm:block lg:-right-8">
              <div className="relative aspect-[4/3]">
                <Image
                  src={aboutWarehouse}
                  alt="Organised warehouse racks holding packaged goods ready for dispatch"
                  fill
                  placeholder="blur"
                  sizes="(min-width: 1024px) 240px, 42vw"
                  className="object-cover"
                />
              </div>
            </div>

            <div className="absolute -top-5 left-3 flex items-center gap-3 rounded-2xl bg-brand-800 px-4 py-3 text-white shadow-[var(--shadow-float)] sm:-left-6">
              <Factory className="h-5 w-5 text-accent-300" aria-hidden="true" />
              <span className="leading-tight">
                <span className="block text-sm font-semibold">Sourced in India</span>
                <span className="block text-xs text-white/70">For international B2B buyers</span>
              </span>
            </div>
          </div>
        </Reveal>

        <div>
          <Reveal>
            <SectionHeading
              id="about-title"
              align="left"
              eyebrow="Who We Are"
              title="A Reliable Partner in Pharmaceutical Exports"
              description="We connect pharmaceutical manufacturers in India with international buyers through structured sourcing, transparent communication and quality-focused export operations."
            />
          </Reveal>

          <ul className="mt-9 space-y-5">
            {pillars.map(({ title, description, icon: Icon }, index) => (
              <li key={title}>
                <Reveal delay={0.06 * (index + 1)} className="flex gap-4">
                  <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl border border-line bg-white text-accent-600 shadow-sm">
                    <Icon className="h-5 w-5" strokeWidth={1.85} aria-hidden="true" />
                  </span>
                  <span>
                    <span className="block font-semibold text-brand-900">{title}</span>
                    <span className="mt-1 block text-[0.9375rem] leading-relaxed text-muted">{description}</span>
                  </span>
                </Reveal>
              </li>
            ))}
          </ul>

          <Reveal delay={0.24}>
            <ButtonLink
              href={routes.about}
              variant="secondary"
              size="lg"
              className="mt-10"
              icon={<ArrowRight className="h-4 w-4" />}
            >
              Discover Our Approach
            </ButtonLink>
          </Reveal>
        </div>
      </Container>
    </section>
  );
}
