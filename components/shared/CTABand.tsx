import Image from "next/image";
import { ArrowRight } from "lucide-react";
import type { ReactNode } from "react";

import ctaShip from "@/public/images/cta-container-ship-ocean.jpg";
import { routes } from "@/lib/site";
import { ButtonLink } from "@/components/ui/Button";
import { Container } from "@/components/ui/Container";
import { Reveal } from "@/components/ui/Reveal";

type CTABandProps = {
  id?: string;
  title?: string;
  description?: ReactNode;
  primary?: { label: string; href: string };
  secondary?: { label: string; href: string };
  className?: string;
};

/** Navy call-to-action band shared by the homepage and every inner page. */
export function CTABand({
  id = "cta",
  title = "Looking for a Reliable Pharmaceutical Supply Partner?",
  description = "Connect with our team to discuss your pharmaceutical sourcing and export requirements.",
  primary = { label: "Request a Quote", href: routes.requestQuote },
  secondary = { label: "Contact Us", href: routes.contact },
  className = "bg-surface",
}: CTABandProps) {
  const headingId = `${id}-title`;
  return (
    <section id={id} aria-labelledby={headingId} className={`py-16 sm:py-20 ${className}`}>
      <Container>
        <Reveal>
          <div className="relative isolate overflow-hidden rounded-3xl bg-brand-900 px-6 py-12 sm:px-12 sm:py-14 lg:px-16">
            <Image src={ctaShip} alt="" fill placeholder="blur" sizes="(min-width: 1280px) 1216px, 100vw" className="-z-20 object-cover" />
            <div
              className="absolute inset-0 -z-10 bg-gradient-to-r from-brand-950/95 via-brand-900/90 to-brand-800/65"
              aria-hidden="true"
            />
            <div className="flex flex-col gap-10 lg:flex-row lg:items-center lg:justify-between">
              <div className="max-w-2xl">
                <h2 id={headingId} className="text-balance text-3xl font-bold tracking-tight text-white sm:text-4xl">
                  {title}
                </h2>
                <p className="mt-4 text-pretty text-base leading-relaxed text-white/75 sm:text-lg">{description}</p>
              </div>
              <div className="flex shrink-0 flex-col gap-3 sm:flex-row">
                <ButtonLink href={primary.href} size="lg" icon={<ArrowRight className="h-4 w-4" />}>
                  {primary.label}
                </ButtonLink>
                <ButtonLink href={secondary.href} size="lg" variant="outline-light">
                  {secondary.label}
                </ButtonLink>
              </div>
            </div>
          </div>
        </Reveal>
      </Container>
    </section>
  );
}
