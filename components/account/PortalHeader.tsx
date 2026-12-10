import Link from "next/link";
import type { ReactNode } from "react";

import { Container } from "@/components/ui/Container";
import { roleLabels } from "@/lib/auth/options";
import type { Me } from "@/lib/auth/types";
import { SignOutButton } from "./AccountActions";

type Tab = { label: string; href: string; current?: boolean };

/** Header for signed-in areas: who is signed in, their role, section tabs and sign-out. */
export function PortalHeader({ me, eyebrow, title, tabs = [], children }: { me: Me; eyebrow: string; title: string; tabs?: Tab[]; children?: ReactNode }) {
  return (
    <section className="border-b border-line bg-gradient-to-b from-mist/70 via-surface to-white">
      <Container className="py-8 sm:py-10">
        <div className="flex flex-col gap-5 sm:flex-row sm:items-start sm:justify-between">
          <div className="min-w-0">
            <p className="text-xs font-semibold uppercase tracking-[0.16em] text-accent-600">{eyebrow}</p>
            <h1 className="mt-2 text-balance text-3xl font-extrabold tracking-tight text-brand-900 sm:text-4xl">{title}</h1>
            <p className="mt-2 text-sm text-muted">
              Signed in as <span className="font-semibold text-ink">{me.user.full_name}</span> · {roleLabels[me.user.role]}
              {me.organization ? <> · {me.organization.legal_name}</> : null}
            </p>
          </div>
          <SignOutButton className="shrink-0 self-start" />
        </div>
        {children}
        {tabs.length ? (
          <nav aria-label="Section" className="mt-6 -mb-px overflow-x-auto">
            <ul className="flex gap-1">
              {tabs.map((tab) => (
                <li key={tab.href}>
                  <Link
                    href={tab.href}
                    aria-current={tab.current ? "page" : undefined}
                    className={`inline-flex h-10 items-center whitespace-nowrap rounded-lg px-3.5 text-sm font-semibold transition-colors ${
                      tab.current ? "bg-white text-brand-800 shadow-sm ring-1 ring-line" : "text-muted hover:bg-white hover:text-brand-800"
                    }`}
                  >
                    {tab.label}
                  </Link>
                </li>
              ))}
            </ul>
          </nav>
        ) : null}
      </Container>
    </section>
  );
}

export function Panel({ title, description, children, id }: { title: string; description?: ReactNode; children: ReactNode; id?: string }) {
  return (
    <section aria-labelledby={id} className="rounded-3xl border border-line bg-white p-5 shadow-[var(--shadow-card)] sm:p-7">
      <h2 id={id} className="text-lg font-bold text-brand-900">{title}</h2>
      {description ? <p className="mt-1 text-sm text-muted">{description}</p> : null}
      <div className="mt-5">{children}</div>
    </section>
  );
}

export function DetailList({ rows }: { rows: [string, ReactNode][] }) {
  return (
    <dl className="divide-y divide-line text-sm">
      {rows.map(([label, value]) => (
        <div key={label} className="grid gap-1 py-3 first:pt-0 last:pb-0 sm:grid-cols-3 sm:gap-4">
          <dt className="text-muted">{label}</dt>
          <dd className="break-words font-medium text-ink sm:col-span-2">{value || "—"}</dd>
        </div>
      ))}
    </dl>
  );
}
