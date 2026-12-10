import Image from "next/image";
import { ArrowRight, Globe, ShieldCheck, Ship } from "lucide-react";

import heroBlister from "@/public/images/hero-pharmaceutical-blister-packs.jpg";
import heroPort from "@/public/images/hero-container-port-aerial.jpg";
import { routes } from "@/lib/site";
import { ButtonLink } from "@/components/ui/Button";
import { Container } from "@/components/ui/Container";
import { Reveal } from "@/components/ui/Reveal";

/** Dashed trade-route arcs drawn over the hero photograph. */
function NetworkArcs() {
  return (
    <svg
      viewBox="0 0 600 500"
      preserveAspectRatio="none"
      className="pointer-events-none absolute inset-0 h-full w-full"
      aria-hidden="true"
      focusable="false"
    >
      <g fill="none" stroke="#FFFFFF" strokeWidth="1.5" strokeDasharray="4 6" strokeLinecap="round" opacity="0.75">
        <path d="M70 330 C 180 130, 360 110, 520 190" />
        <path d="M70 330 C 210 240, 330 250, 470 380" />
      </g>
      <g fill="#FFFFFF">
        <circle cx="70" cy="330" r="5" />
        <circle cx="520" cy="190" r="4" />
        <circle cx="470" cy="380" r="4" />
      </g>
      <circle cx="70" cy="330" r="11" fill="none" stroke="#FFFFFF" opacity="0.5" />
    </svg>
  );
}

export function Hero() {
  return (
    <section
      id="home"
      aria-labelledby="hero-title"
      className="hero-shell relative overflow-hidden bg-gradient-to-b from-mist/70 via-surface to-white"
    >
      {/* Subtle global-network texture, faded toward the copy side. */}
      <div
        className="bg-dot-grid pointer-events-none absolute inset-0 [mask-image:radial-gradient(ellipse_at_75%_40%,black_10%,transparent_65%)]"
        aria-hidden="true"
      />

      {/* Desktop (lg+): spacing, heading and image scale with viewport height; see .hero-shell. */}
      <Container className="relative grid items-center gap-12 pb-14 pt-8 sm:gap-14 sm:pt-14 lg:grid-cols-[minmax(0,1.05fr)_minmax(0,1fr)] lg:gap-12 lg:py-[var(--hero-pad)] xl:gap-16">
        <div className="min-w-0">
          <Reveal onMount>
            <p className="inline-flex items-center gap-2 rounded-full border border-accent-500/25 bg-white px-3.5 py-1.5 text-xs font-semibold text-accent-700 shadow-sm sm:text-[0.8125rem]">
              <span className="h-1.5 w-1.5 rounded-full bg-accent-500" aria-hidden="true" />
              India-based pharmaceutical merchant exporter
            </p>
          </Reveal>

          <Reveal onMount delay={0.08}>
            <h1
              id="hero-title"
              className="mt-5 text-balance text-[clamp(2rem,10vw,2.375rem)] font-extrabold leading-[1.08] sm:mt-6 tracking-tight text-brand-900 sm:text-5xl lg:mt-[var(--hero-gap)] lg:text-[length:var(--hero-title)]"
            >
              Reliable Pharmaceutical Exports for a{" "}
              <span className="text-accent-600">Healthier World</span>
            </h1>
          </Reveal>

          <Reveal onMount delay={0.16}>
            <p className="mt-6 max-w-xl text-pretty text-base leading-relaxed text-muted sm:text-lg lg:mt-[var(--hero-gap)]">
              Connecting trusted pharmaceutical manufacturers with international healthcare
              markets through reliable sourcing, quality-focused processes and efficient export
              solutions.
            </p>
          </Reveal>

          <Reveal onMount delay={0.24}>
            <div className="mt-9 flex flex-col gap-3 sm:flex-row lg:mt-[var(--hero-gap-lg)]">
              <ButtonLink href={routes.requestQuote} size="lg" icon={<ArrowRight className="h-4 w-4" />}>
                Request a Quote
              </ButtonLink>
              <ButtonLink href={routes.products} size="lg" variant="secondary">
                Explore Products
              </ButtonLink>
            </div>
          </Reveal>

          <Reveal onMount delay={0.32}>
            <dl className="mt-10 flex flex-wrap items-center gap-x-6 gap-y-3 border-t border-line pt-6 text-sm lg:mt-[var(--hero-gap-lg)] lg:pt-[var(--hero-gap)]">
              <div className="flex items-center gap-2">
                <dt className="text-muted">Sourcing base</dt>
                <dd className="font-semibold text-brand-900">India</dd>
              </div>
              <div className="hidden h-4 w-px bg-line sm:block" aria-hidden="true" />
              <div className="flex items-center gap-2.5">
                <dt className="text-muted">Initial markets</dt>
                <dd className="flex items-center gap-3 font-semibold text-brand-900">
                  <span className="inline-flex items-center gap-1.5">
                    <Image src="/images/flags/nepal.svg" alt="" width={20} height={15} className="h-[15px] w-5 object-contain" />
                    Nepal
                  </span>
                  <span className="inline-flex items-center gap-1.5">
                    <Image src="/images/flags/kenya.svg" alt="" width={20} height={15} className="h-[15px] w-5 rounded-[2px] object-cover ring-1 ring-black/5" />
                    Kenya
                  </span>
                </dd>
              </div>
            </dl>
          </Reveal>
        </div>

        <Reveal onMount delay={0.12} y={24} className="relative min-w-0">
          {/*
           * The floating cards overhang the photo. That overhang is reserved as
           * padding on this wrapper (top 1.25rem, bottom 2.5rem, left 1.5–2.5rem),
           * so the cards always sit inside the layout box and can never be clipped
           * by the section or pushed below the visible area.
           */}
          <div className="relative mx-auto w-full max-w-xl pt-5 sm:pb-10 sm:pl-6 lg:ml-auto lg:mr-0 lg:max-w-[var(--hero-media-w)] lg:pl-10">
            <div className="relative aspect-[6/5] overflow-hidden rounded-3xl shadow-[var(--shadow-float)] ring-1 ring-brand-900/5">
              <Image
                src={heroBlister}
                alt="Blister packs of pharmaceutical tablets and capsules ready for export"
                fill
                priority
                placeholder="blur"
                sizes="(min-width: 1280px) 576px, (min-width: 1024px) 46vw, 100vw"
                className="object-cover"
              />
              <div className="absolute inset-0 bg-gradient-to-tr from-brand-950/45 via-brand-900/10 to-transparent" aria-hidden="true" />
              <NetworkArcs />

              <div className="absolute bottom-4 right-4 inline-flex items-center gap-2 rounded-xl bg-white/95 px-3 py-2 text-xs font-semibold text-brand-900 shadow-sm sm:bottom-5 sm:right-5 sm:text-sm">
                <ShieldCheck className="h-4 w-4 text-accent-600" aria-hidden="true" />
                Verified Indian manufacturers
              </div>
            </div>

            <div className="absolute left-3 top-0 flex items-center gap-3 rounded-2xl border border-line bg-white px-4 py-3 shadow-[var(--shadow-float)] sm:left-0">
              <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-accent-100 text-accent-700">
                <Globe className="h-5 w-5" aria-hidden="true" />
              </span>
              <span className="leading-tight">
                <span className="block text-sm font-semibold text-brand-900">Global supply network</span>
                <span className="block text-xs text-muted">India to Nepal &amp; Kenya</span>
              </span>
            </div>

            <figure className="absolute bottom-0 left-0 hidden w-[44%] rounded-2xl border border-line bg-white p-2 shadow-[var(--shadow-float)] sm:block">
              <div className="relative aspect-[16/10] overflow-hidden rounded-xl">
                <Image
                  src={heroPort}
                  alt="Aerial view of a cargo ship being loaded with shipping containers at a port"
                  fill
                  placeholder="blur"
                  sizes="(min-width: 1024px) 256px, 44vw"
                  className="object-cover"
                />
              </div>
              <figcaption className="flex items-center gap-2 px-1.5 pb-1 pt-2.5 text-xs font-semibold text-brand-900">
                <Ship className="h-4 w-4 shrink-0 text-accent-600" aria-hidden="true" />
                Export logistics coordination
              </figcaption>
            </figure>
          </div>
        </Reveal>
      </Container>
    </section>
  );
}
