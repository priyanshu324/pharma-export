import Image, { type StaticImageData } from "next/image";
import type { ReactNode } from "react";

import { Breadcrumbs, type Crumb } from "@/components/ui/Breadcrumbs";
import { Container } from "@/components/ui/Container";
import { Reveal } from "@/components/ui/Reveal";

type PageHeroProps = {
  eyebrow: string;
  title: ReactNode;
  description?: ReactNode;
  breadcrumbs: Crumb[];
  image?: StaticImageData;
  imageAlt?: string;
  /** Optional buttons or extra content under the description. */
  children?: ReactNode;
};

/**
 * Shared header for every inner page: breadcrumbs, eyebrow, H1, intro and an
 * optional photograph. Matches the homepage hero's palette at a smaller scale.
 */
export function PageHero({ eyebrow, title, description, breadcrumbs, image, imageAlt = "", children }: PageHeroProps) {
  return (
    <section className="relative overflow-hidden border-b border-line bg-gradient-to-b from-mist/70 via-surface to-white">
      <div
        className="bg-dot-grid pointer-events-none absolute inset-0 [mask-image:radial-gradient(ellipse_at_80%_30%,black_5%,transparent_60%)]"
        aria-hidden="true"
      />
      <Container
        className={`relative grid items-center gap-10 py-12 sm:py-16 ${image ? "lg:grid-cols-12 lg:gap-12 lg:py-20" : "lg:py-20"}`}
      >
        <div className={image ? "lg:col-span-7" : "max-w-3xl"}>
          <Reveal onMount>
            <Breadcrumbs items={breadcrumbs} />
          </Reveal>
          <Reveal onMount delay={0.05}>
            <p className="mt-6 text-xs font-semibold uppercase tracking-[0.16em] text-accent-600">{eyebrow}</p>
            <h1 className="mt-3 text-balance text-4xl font-extrabold leading-[1.1] tracking-tight text-brand-900 sm:text-5xl">
              {title}
            </h1>
          </Reveal>
          {description ? (
            <Reveal onMount delay={0.1}>
              <p className="mt-5 max-w-2xl text-pretty text-base leading-relaxed text-muted sm:text-lg">{description}</p>
            </Reveal>
          ) : null}
          {children ? (
            <Reveal onMount delay={0.15}>
              <div className="mt-8">{children}</div>
            </Reveal>
          ) : null}
        </div>

        {image ? (
          <Reveal onMount delay={0.1} y={20} className="lg:col-span-5">
            <div className="relative aspect-[4/3] overflow-hidden rounded-3xl shadow-[var(--shadow-float)] ring-1 ring-brand-900/5">
              <Image
                src={image}
                alt={imageAlt}
                fill
                priority
                placeholder="blur"
                sizes="(min-width: 1280px) 480px, (min-width: 1024px) 40vw, 100vw"
                className="object-cover"
              />
            </div>
          </Reveal>
        ) : null}
      </Container>
    </section>
  );
}
