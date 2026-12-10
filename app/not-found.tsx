import Link from "next/link";
import type { Metadata } from "next";
import { ArrowRight, SearchX } from "lucide-react";

import { routes } from "@/lib/site";
import { ButtonLink } from "@/components/ui/Button";
import { Container } from "@/components/ui/Container";

export const metadata: Metadata = {
  title: "Page not found",
  robots: { index: false },
};

const suggestions = [
  { label: "Products", href: routes.products },
  { label: "Markets", href: routes.markets },
  { label: "Quality & Compliance", href: routes.quality },
  { label: "Contact Us", href: routes.contact },
];

export default function NotFound() {
  return (
    <section className="bg-gradient-to-b from-mist/70 via-surface to-white">
      <Container className="flex flex-col items-center py-24 text-center sm:py-32">
        <span className="flex h-16 w-16 items-center justify-center rounded-2xl bg-white text-accent-600 shadow-[var(--shadow-card)]">
          <SearchX className="h-8 w-8" aria-hidden="true" />
        </span>
        <p className="mt-8 text-sm font-semibold uppercase tracking-[0.16em] text-accent-600">404 error</p>
        <h1 className="mt-3 text-balance text-4xl font-extrabold tracking-tight text-brand-900 sm:text-5xl">
          We couldn&apos;t find that page
        </h1>
        <p className="mt-4 max-w-xl text-pretty text-lg leading-relaxed text-muted">
          The page may have moved, or the link may be incorrect. Product listings are demonstration data and may change.
        </p>
        <div className="mt-8 flex flex-col gap-3 sm:flex-row">
          <ButtonLink href={routes.home} size="lg" icon={<ArrowRight className="h-4 w-4" />}>
            Go to homepage
          </ButtonLink>
          <ButtonLink href={routes.products} size="lg" variant="secondary">
            Browse products
          </ButtonLink>
        </div>
        <nav aria-label="Popular pages" className="mt-12">
          <ul className="flex flex-wrap justify-center gap-x-6 gap-y-2 text-sm">
            {suggestions.map((item) => (
              <li key={item.href}>
                <Link href={item.href} className="font-semibold text-accent-600 hover:text-accent-700">
                  {item.label}
                </Link>
              </li>
            ))}
          </ul>
        </nav>
      </Container>
    </section>
  );
}
