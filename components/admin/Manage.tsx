/**
 * Shared management building blocks for admin list and detail pages: the page toolbar (description,
 * search, create and export), the permission guard, the access-denied notice and the archive dialog.
 * Tables, filter chips and pagination are in Kit.tsx; forms are ApiForm.
 */

import Link from "next/link";
import type { ReactNode } from "react";

import { ApiForm } from "@/components/admin/ApiForm";
import { can, type AdminAction, type AdminModule } from "@/lib/auth/capabilities";
import type { Me } from "@/lib/auth/types";

const buttonBase = "inline-flex h-10 items-center whitespace-nowrap rounded-xl px-4 text-sm font-semibold transition-colors";
const secondary = `${buttonBase} border border-brand-800/25 bg-white text-brand-800 hover:border-brand-800`;
const primary = `${buttonBase} bg-brand-800 text-white hover:bg-brand-900`;

/** Renders its children only when the staff member may use `action` in `module` (the API checks again). */
export function Can({ me, module, action = "view", children, fallback = null }: {
  me: Me; module: AdminModule; action?: AdminAction; children: ReactNode; fallback?: ReactNode;
}) {
  return <>{can(me, module, action) ? children : fallback}</>;
}

export function AccessDenied({ what = "this record", backHref, backLabel = "Back" }: { what?: string; backHref?: string; backLabel?: string }) {
  return (
    <div role="alert" className="rounded-3xl border border-line bg-white p-8 text-center shadow-[var(--shadow-card)]">
      <p className="text-base font-semibold text-brand-900">You do not have access to {what}.</p>
      <p className="mt-2 text-sm text-muted">Your role does not include this. Ask a super administrator if you need it for your work.</p>
      {backHref ? <Link href={backHref} className="mt-4 inline-block text-sm font-semibold text-brand-800 hover:underline">{backLabel}</Link> : null}
    </div>
  );
}

/** A GET search form that keeps the other filters as hidden fields. */
export function SearchForm({ action, q, placeholder, keep = {} }: { action: string; q: string; placeholder: string; keep?: Record<string, string> }) {
  return (
    <form action={action} method="get" role="search" className="flex min-w-0 flex-1 gap-2 sm:max-w-md">
      {Object.entries(keep).filter(([, v]) => v).map(([k, v]) => <input key={k} type="hidden" name={k} value={v} />)}
      <label className="sr-only" htmlFor={`search-${action}`}>Search</label>
      <input id={`search-${action}`} name="q" type="search" defaultValue={q} placeholder={placeholder} maxLength={80}
        className="h-10 min-w-0 flex-1 rounded-xl border border-line bg-white px-3 text-sm text-ink placeholder:text-muted focus:border-brand-800 focus:outline-none" />
      <button type="submit" className={secondary}>Search</button>
    </form>
  );
}

/** Download link for a CSV export. Shown only with the export capability; the backend checks again and audits it. */
export function ExportLink({ me, module, href, label = "Export CSV" }: { me: Me; module: AdminModule; href: string; label?: string }) {
  if (!can(me, module, "export")) return null;
  return <a href={href} download className={secondary}>{label}</a>;
}

/** Link to the create form (on the same page or its own page), shown only with the create capability. */
export function CreateLink({ me, module, href, label }: { me: Me; module: AdminModule; href: string; label: string }) {
  if (!can(me, module, "create")) return null;
  return <Link href={href} className={primary}>{label}</Link>;
}

/** Description, search and the record actions above a list. */
export function ListToolbar({ description, search, actions }: { description?: ReactNode; search?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="space-y-3">
      {description ? <p className="max-w-3xl text-sm text-muted">{description}</p> : null}
      <div className="flex flex-wrap items-center gap-3">
        {search}
        <div className="ml-auto flex flex-wrap gap-2">{actions}</div>
      </div>
    </div>
  );
}

export function exportHref(path: string, filters: Record<string, string>): string {
  const q = new URLSearchParams(Object.entries(filters).filter(([, v]) => v));
  return q.toString() ? `${path}?${q}` : path;
}

/**
 * Archive / deactivate / restore with a required reason and a confirmation step. Archiving never deletes:
 * the backend refuses it while other records depend on this one and keeps all history.
 */
export function ArchiveDialog({ endpoint, label, confirm, description, restore = false }: {
  endpoint: string; label: string; confirm: string; description?: string; restore?: boolean;
}) {
  return (
    <div className="space-y-3">
      {description ? <p className="text-sm text-muted">{description}</p> : null}
      <ApiForm endpoint={endpoint} submitLabel={label} success="Updated." variant={restore ? "secondary" : "danger"} confirm={confirm}
        fields={[{ name: "reason", label: "Reason (kept in the audit log)", type: "textarea", wide: true,
          hint: "At least 10 characters.", placeholder: restore ? "Why it is coming back into use" : "Why it is no longer in use" }]} />
    </div>
  );
}
