import Link from "next/link";
import type { ReactNode } from "react";

import { PortalHeader } from "@/components/account/PortalHeader";
import { PortalLocked } from "@/components/portal/PortalLocked";
import { Container } from "@/components/ui/Container";
import type { Me } from "@/lib/auth/types";
import { adminTabs, portalTabs, type AdminSection } from "@/lib/portal/server";

/** Header, tabs and container for an admin page. */
export function AdminFrame({ me, section, eyebrow = "Admin", title, header, children }: {
  me: Me; section: AdminSection; eyebrow?: string; title: string; header?: ReactNode; children: ReactNode;
}) {
  return (
    <>
      <PortalHeader me={me} eyebrow={eyebrow} title={title} tabs={adminTabs(me, section)}>{header}</PortalHeader>
      <Container className="py-8 sm:py-12">{children}</Container>
    </>
  );
}

/** Header, tabs and container for a buyer portal page; shows the locked notice when access is denied. */
export function BuyerFrame({ me, section, eyebrow = "Buyer portal", title, denied, header, children }: {
  me: Me; section: "orders" | "shipments" | "payments" | "documents"; eyebrow?: string; title: string; denied: string | null; header?: ReactNode; children: ReactNode;
}) {
  return (
    <>
      <PortalHeader me={me} eyebrow={eyebrow} title={title} tabs={portalTabs(me, section)}>{header}</PortalHeader>
      <Container className="py-8 sm:py-12">{denied ? <PortalLocked me={me} message={denied} /> : children}</Container>
    </>
  );
}

/** Server-rendered building blocks shared by the operations pages. */

export type Column<T> = { header: string; cell: (row: T) => ReactNode; align?: "right" };

export function SimpleTable<T>({ rows, columns, caption, empty, minWidth = 760 }: { rows: T[]; columns: Column<T>[]; caption: string; empty: string; minWidth?: number }) {
  return (
    // A focusable, named region so keyboard users can scroll a table wider than the screen (WCAG 2.1.1).
    <div role="region" aria-label={caption} tabIndex={0}
      className="overflow-x-auto rounded-3xl border border-line bg-white shadow-[var(--shadow-card)] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent-500">
      <table className="w-full text-left text-sm" style={{ minWidth }}>
        <caption className="sr-only">{caption}</caption>
        <thead className="border-b border-line bg-surface text-xs font-semibold uppercase tracking-wider text-muted">
          <tr>
            {columns.map((c) => (
              <th key={c.header} scope="col" className={`px-5 py-3 ${c.align === "right" ? "text-right" : ""}`}>{c.header}</th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-line">
          {rows.map((row, i) => (
            <tr key={i} className="align-top hover:bg-mist/30">
              {columns.map((c) => (
                <td key={c.header} className={`px-5 py-4 text-ink ${c.align === "right" ? "whitespace-nowrap text-right" : ""}`}>{c.cell(row)}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
      {rows.length === 0 ? <p className="px-5 py-10 text-center text-sm text-muted">{empty}</p> : null}
    </div>
  );
}

export function FilterChips({ base, param, current, options, extra = {} }: {
  base: string; param: string; current: string; options: { value: string; label: string; count?: number }[]; extra?: Record<string, string>;
}) {
  const href = (value: string) => {
    const q = new URLSearchParams({ ...extra, ...(value ? { [param]: value } : {}) });
    for (const [k, v] of [...q.entries()]) if (!v) q.delete(k);
    return q.toString() ? `${base}?${q}` : base;
  };
  return (
    <nav aria-label="Filter" className="-mx-1 overflow-x-auto px-1 pb-1">
      <ul className="flex gap-1.5">
        {options.map((o) => {
          const on = current === o.value;
          return (
            <li key={o.value || "all"}>
              <Link
                href={href(o.value)}
                aria-current={on ? "page" : undefined}
                className={`inline-flex h-9 items-center gap-1.5 whitespace-nowrap rounded-full px-3.5 text-sm font-semibold ring-1 ring-inset transition-colors ${
                  on ? "bg-brand-800 text-white ring-brand-800" : "bg-white text-ink ring-line hover:ring-brand-800/40"
                }`}
              >
                {o.label}
                {o.count !== undefined ? <span className={on ? "text-white/75" : "text-muted"}>{o.count}</span> : null}
              </Link>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}

export function Pager({ page, pages, href }: { page: number; pages: number; href: (page: number) => string }) {
  if (pages <= 1) return null;
  return (
    <nav aria-label="Pagination" className="mt-6 flex items-center justify-between text-sm">
      {page > 1 ? <Link href={href(page - 1)} className="font-semibold text-brand-800 hover:underline">Previous</Link> : <span />}
      <span className="text-muted">Page {page} of {pages}</span>
      {page < pages ? <Link href={href(page + 1)} className="font-semibold text-brand-800 hover:underline">Next</Link> : <span />}
    </nav>
  );
}

export function RowLink({ href, children, sub }: { href: string; children: ReactNode; sub?: ReactNode }) {
  return (
    <>
      <Link href={href} className="font-semibold text-brand-800 underline-offset-2 hover:underline">{children}</Link>
      {sub ? <span className="block text-xs text-muted">{sub}</span> : null}
    </>
  );
}

export function Stat({ label, value, href, tone }: { label: string; value: ReactNode; href?: string; tone?: "warn" }) {
  const body = (
    <>
      <span className={`block text-2xl font-extrabold ${tone === "warn" ? "text-red-800" : "text-brand-900"}`}>{value}</span>
      <span className="block text-sm text-muted">{label}</span>
    </>
  );
  const cls = "block rounded-2xl border border-line bg-white p-4";
  return href ? <Link href={href} className={`${cls} transition-colors hover:border-accent-500 hover:bg-mist/40`}>{body}</Link> : <div className={cls}>{body}</div>;
}

export const pick = (v: string | string[] | undefined) => (Array.isArray(v) ? v[0] : v) ?? "";
export const pageOf = (v: string | string[] | undefined) => Math.max(1, Math.min(1000, Number.parseInt(pick(v), 10) || 1));
