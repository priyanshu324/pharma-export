import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { Suspense, type ReactNode } from "react";

import { Panel } from "@/components/account/PortalHeader";
import { AdminFrame } from "@/components/admin/Kit";
import { PageSkeleton } from "@/components/layout/PageSkeleton";
import { StatusPill } from "@/components/rfq/Display";
import { can } from "@/lib/auth/capabilities";
import { authRoutes, roleLabels } from "@/lib/auth/options";
import { BackendError, backendGet, requireUser } from "@/lib/auth/server";
import type { Role } from "@/lib/auth/types";
import { formatDateTime } from "@/lib/portal/labels";
import { actionLabel, moduleLabels, outcomeLabels, outcomeTone } from "@/lib/staff/labels";
import type { AuditEventDetail } from "@/lib/staff/types";

export const metadata: Metadata = { title: "Audit event", robots: { index: false, follow: false } };
export const instant = false;

function show(value: unknown): string {
  if (value === null || value === undefined || value === "") return "—";
  if (typeof value === "object") return JSON.stringify(value, null, 1);
  return String(value);
}

export default function AuditEventPage({ params }: PageProps<"/admin/audit-logs/[id]">) {
  return (
    <Suspense fallback={<PageSkeleton label="Loading the audit event…" />}>
      <AuditEventView params={params} />
    </Suspense>
  );
}

async function AuditEventView({ params }: { params: PageProps<"/admin/audit-logs/[id]">["params"] }) {
  const { id } = await params;
  const me = await requireUser({ next: `${authRoutes.adminAuditLogs}/${id}`, staff: true, module: "audit" });
  let e: AuditEventDetail;
  try {
    const data = await backendGet<{ event: AuditEventDetail }>(`/api/admin/audit-logs/${encodeURIComponent(id)}`);
    if (!data) notFound();
    e = data.event;
  } catch (error) {
    if (error instanceof BackendError && error.status === 404) notFound();
    throw error;
  }
  const canManageStaff = can(me, "staff", "view");
  const changedKeys = [...new Set([...Object.keys(e.before ?? {}), ...Object.keys(e.after ?? {})])];
  const facts: [string, ReactNode][] = [
    ["Event reference", <code key="id" className="break-all text-xs">{e.id}</code>],
    ["Timestamp", <span key="t">{formatDateTime(e.created_at)} <span className="text-xs text-muted">({e.created_at} UTC)</span></span>],
    ["Actor", e.actor ? (
      <span key="a">
        {e.actor.id && canManageStaff && e.actor.role && !e.actor.role.startsWith("buyer")
          ? <Link href={`${authRoutes.adminStaff}/${e.actor.id}`} className="font-semibold text-brand-800 hover:underline">{e.actor.name ?? "Unknown user"}</Link>
          : e.actor.name ?? "Unknown user"}
        {e.actor.role ? <span className="text-muted"> · {roleLabels[e.actor.role as Role] ?? e.actor.role}</span> : null}
      </span>
    ) : "Visitor or system"],
    ["Action", <span key="ac">{actionLabel(e.action)} <code className="text-xs text-muted">{e.action}</code></span>],
    ["Module", moduleLabels[e.module] ?? e.module],
    ["Outcome", <StatusPill key="o" label={outcomeLabels[e.outcome]} tone={outcomeTone(e.outcome)} />],
    ["Affected record", e.target ? `${e.target.type}${e.target_label ? `: ${e.target_label}` : ""}${e.target.id ? ` (${e.target.id})` : ""}` : "—"],
    ["Request correlation id", e.request_id
      ? <Link key="r" href={`${authRoutes.adminAuditLogs}?q=${encodeURIComponent(e.request_id)}`} className="font-mono text-xs font-semibold text-brand-800 hover:underline">{e.request_id}</Link>
      : "—"],
    ["IP address", e.ip ?? "—"],
    ["Browser", e.user_agent ? <span key="ua" className="break-words text-xs">{e.user_agent}</span> : "—"],
    ["Reason given", e.reason ?? "—"],
  ];
  const metadata = Object.entries(e.metadata ?? {});

  return (
    <AdminFrame me={me} section="audit" title="Audit event"
      header={<div className="mt-3 text-sm"><Link href={authRoutes.adminAuditLogs} className="font-semibold text-brand-800 hover:underline">Back to the audit log</Link></div>}>
      <div className="grid gap-6 lg:grid-cols-3">
        <div className="space-y-6 lg:col-span-2">
          <Panel title={actionLabel(e.action)} id="event-summary">
            <dl className="grid gap-x-6 gap-y-3 text-sm sm:grid-cols-2">
              {facts.map(([label, value]) => (
                <div key={label}>
                  <dt className="font-semibold text-brand-900">{label}</dt>
                  <dd className="break-words text-ink">{value}</dd>
                </div>
              ))}
            </dl>
          </Panel>

          <Panel title="Before and after" id="event-changes" description="Secrets such as passwords and tokens are never stored and show as [redacted] if present.">
            {changedKeys.length === 0 ? <p className="text-sm text-muted">This event did not record a change of values.</p> : (
              <div className="overflow-x-auto">
                <table className="w-full min-w-[520px] text-left text-sm">
                  <caption className="sr-only">Values before and after the change</caption>
                  <thead className="text-xs font-semibold uppercase tracking-wider text-muted">
                    <tr><th scope="col" className="py-2 pr-4">Field</th><th scope="col" className="py-2 pr-4">Before</th><th scope="col" className="py-2">After</th></tr>
                  </thead>
                  <tbody className="divide-y divide-line align-top">
                    {changedKeys.map((k) => (
                      <tr key={k}>
                        <th scope="row" className="py-2 pr-4 font-semibold text-brand-900">{k}</th>
                        <td className="whitespace-pre-wrap break-words py-2 pr-4 text-ink">{show(e.before?.[k])}</td>
                        <td className="whitespace-pre-wrap break-words py-2 text-ink">{show(e.after?.[k])}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Panel>
        </div>

        <div className="space-y-6">
          <Panel title="Details" id="event-metadata">
            {metadata.length === 0 ? <p className="text-sm text-muted">No further details.</p> : (
              <dl className="space-y-2 text-sm">
                {metadata.map(([k, v]) => (
                  <div key={k}>
                    <dt className="font-semibold text-brand-900">{k}</dt>
                    <dd className="whitespace-pre-wrap break-words text-ink">{show(v)}</dd>
                  </div>
                ))}
              </dl>
            )}
          </Panel>
          <Panel title="Same request" id="event-related" description="Other events written by the same request.">
            {e.related.length === 0 ? <p className="text-sm text-muted">None.</p> : (
              <ul className="space-y-2 text-sm">
                {e.related.map((r) => (
                  <li key={r.id}>
                    <Link href={`${authRoutes.adminAuditLogs}/${r.id}`} className="font-semibold text-brand-800 hover:underline">{actionLabel(r.action)}</Link>
                    <span className="block text-xs text-muted">{formatDateTime(r.created_at)}</span>
                  </li>
                ))}
              </ul>
            )}
          </Panel>
        </div>
      </div>
    </AdminFrame>
  );
}
