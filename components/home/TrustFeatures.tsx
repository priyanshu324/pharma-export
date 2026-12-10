import { FileCheck2, Globe, Layers, ShieldCheck, type LucideIcon } from "lucide-react";

import { Container } from "@/components/ui/Container";
import { Reveal } from "@/components/ui/Reveal";
import { SectionHeading } from "@/components/ui/SectionHeading";

type Feature = { title: string; description: string; icon: LucideIcon };

const features: Feature[] = [
  {
    title: "Trusted Sourcing",
    description: "Working with verified pharmaceutical manufacturers.",
    icon: ShieldCheck,
  },
  {
    title: "Global Supply",
    description: "Supporting international pharmaceutical procurement.",
    icon: Globe,
  },
  {
    title: "Wide Product Portfolio",
    description: "General and specialized pharmaceutical formulations.",
    icon: Layers,
  },
  {
    title: "Export Support",
    description: "Documentation and logistics coordination.",
    icon: FileCheck2,
  },
];

export function TrustFeatures() {
  return (
    <section id="quality" aria-labelledby="quality-title" className="bg-surface py-20 sm:py-24">
      <Container>
        <Reveal>
          <SectionHeading
            id="quality-title"
            eyebrow="Quality & Compliance"
            title="Built on Trusted Sourcing and Quality-Focused Processes"
            description="Our supply model is built around verified Indian manufacturers, transparent communication and careful export documentation."
          />
        </Reveal>

        <ul className="mt-14 grid gap-5 sm:grid-cols-2 lg:grid-cols-4">
          {features.map(({ title, description, icon: Icon }, index) => (
            <li key={title}>
              <Reveal delay={index * 0.07} className="h-full">
                <article className="group relative h-full overflow-hidden rounded-2xl border border-line bg-white p-6 shadow-[var(--shadow-card)] transition-[transform,box-shadow,border-color] duration-300 ease-out hover:-translate-y-1 hover:border-accent-300 hover:shadow-[var(--shadow-card-hover)] motion-reduce:hover:translate-y-0">
                  <span
                    className="absolute inset-x-6 top-0 h-0.5 origin-left scale-x-0 rounded-full bg-accent-500 transition-transform duration-300 group-hover:scale-x-100"
                    aria-hidden="true"
                  />
                  <span className="flex h-12 w-12 items-center justify-center rounded-xl bg-mist text-brand-800 transition-colors duration-300 group-hover:bg-brand-800 group-hover:text-white">
                    <Icon className="h-6 w-6" strokeWidth={1.75} aria-hidden="true" />
                  </span>
                  <h3 className="mt-5 text-lg font-semibold text-brand-900">{title}</h3>
                  <p className="mt-2 text-[0.9375rem] leading-relaxed text-muted">{description}</p>
                </article>
              </Reveal>
            </li>
          ))}
        </ul>
      </Container>
    </section>
  );
}
