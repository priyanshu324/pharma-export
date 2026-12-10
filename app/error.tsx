"use client"; // Error boundaries must be Client Components

import Link from "next/link";
import { useEffect } from "react";
import { RotateCcw, TriangleAlert } from "lucide-react";

import { routes } from "@/lib/site";
import { Container } from "@/components/ui/Container";

export default function RouteError({ error, retry }: { error: unknown; retry: () => void }) {
  useEffect(() => {
    // Surface the failure for debugging; replace with an error-reporting service later.
    console.error(error);
  }, [error]);

  const digest =
    error instanceof Error && "digest" in error && typeof error.digest === "string" ? error.digest : null;

  return (
    <section className="bg-surface">
      <Container className="flex flex-col items-center py-24 text-center sm:py-32">
        <span className="flex h-16 w-16 items-center justify-center rounded-2xl bg-white text-amber-600 shadow-[var(--shadow-card)]">
          <TriangleAlert className="h-8 w-8" aria-hidden="true" />
        </span>
        <h1 className="mt-8 text-balance text-4xl font-extrabold tracking-tight text-brand-900">
          Something went wrong
        </h1>
        <p className="mt-4 max-w-xl text-pretty text-lg leading-relaxed text-muted">
          This page could not be loaded. Please try again, or return to the homepage.
        </p>
        {digest ? <p className="mt-2 text-xs text-muted">Reference: {digest}</p> : null}
        <div className="mt-8 flex flex-col gap-3 sm:flex-row">
          <button
            type="button"
            onClick={() => retry()}
            className="inline-flex h-12 items-center justify-center gap-2 rounded-xl bg-accent-600 px-6 font-semibold text-white transition-colors hover:bg-accent-700"
          >
            <RotateCcw className="h-4 w-4" aria-hidden="true" />
            Try again
          </button>
          <Link
            href={routes.home}
            className="inline-flex h-12 items-center justify-center rounded-xl border border-brand-800/25 bg-white px-6 font-semibold text-brand-800 transition-colors hover:border-brand-800 hover:bg-brand-50"
          >
            Go to homepage
          </Link>
        </div>
      </Container>
    </section>
  );
}
