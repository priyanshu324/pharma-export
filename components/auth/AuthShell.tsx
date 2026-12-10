import type { ReactNode } from "react";

import { Container } from "@/components/ui/Container";

type AuthShellProps = {
  eyebrow: string;
  title: string;
  description?: ReactNode;
  width?: "narrow" | "wide";
  children: ReactNode;
  footer?: ReactNode;
};

/** Shared frame for sign-in, registration and password pages, in the site's hero palette. */
export function AuthShell({ eyebrow, title, description, width = "narrow", children, footer }: AuthShellProps) {
  return (
    <section className="relative overflow-hidden bg-gradient-to-b from-mist/70 via-surface to-white">
      <div
        className="bg-dot-grid pointer-events-none absolute inset-0 [mask-image:radial-gradient(ellipse_at_80%_20%,black_5%,transparent_60%)]"
        aria-hidden="true"
      />
      <Container className="relative py-12 sm:py-16 lg:py-20">
        <div className={`mx-auto ${width === "wide" ? "max-w-3xl" : "max-w-lg"}`}>
          <p className="text-xs font-semibold uppercase tracking-[0.16em] text-accent-600">{eyebrow}</p>
          <h1 className="mt-3 text-balance text-3xl font-extrabold leading-tight tracking-tight text-brand-900 sm:text-4xl">{title}</h1>
          {description ? <p className="mt-3 text-pretty text-base leading-relaxed text-muted">{description}</p> : null}
          <div className="mt-8 rounded-3xl border border-line bg-white p-5 shadow-[var(--shadow-card)] sm:p-8">{children}</div>
          {footer ? <div className="mt-6 text-center text-sm text-muted">{footer}</div> : null}
        </div>
      </Container>
    </section>
  );
}

export function AuthCardSkeleton({ rows = 3 }: { rows?: number }) {
  return (
    <div className="space-y-5" aria-hidden="true">
      {Array.from({ length: rows }, (_, i) => (
        <div key={i}>
          <div className="h-4 w-32 animate-pulse rounded bg-line motion-reduce:animate-none" />
          <div className="mt-2 h-12 animate-pulse rounded-xl bg-surface motion-reduce:animate-none" />
        </div>
      ))}
      <div className="h-12 w-40 animate-pulse rounded-xl bg-line motion-reduce:animate-none" />
    </div>
  );
}
