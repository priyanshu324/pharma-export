import type { Metadata } from "next";
import Link from "next/link";
import { Suspense } from "react";

import { AdminFrame } from "@/components/admin/Kit";
import { PageSkeleton } from "@/components/layout/PageSkeleton";
import { Notice } from "@/components/ui/Notice";
import { authRoutes } from "@/lib/auth/options";
import { backendGet, requireUser } from "@/lib/auth/server";
import { formatDateTime } from "@/lib/portal/labels";

export const metadata: Metadata = { title: "System check", robots: { index: false, follow: false } };

// The shape returned by GET /api/admin/system/status (backend/app/monitoring.py, snapshot).
type Snapshot = {
  status: "ok" | "attention";
  checked_at: string;
  problems: string[];
  checks: {
    database: { ok: boolean; topology: string };
    worker: { last_ok_at: string | null; minutes_since_ok: number | null; last_run_ok: boolean | null; stale: boolean };
    follow_ups: { failed: number; overdue: number; stuck: number };
    pending_audits: Record<string, number>;
    intents: { payments: number; dispatches: number };
    malware_scanner?: { ok: boolean };
  };
};

export default function SystemPage() {
  return (
    <Suspense fallback={<PageSkeleton label="Checking the system…" />}>
      <SystemCheck />
    </Suspense>
  );
}

function Row({ label, value, bad }: { label: string; value: string; bad: boolean }) {
  return (
    <div className="flex items-baseline justify-between gap-4 border-b border-line py-3 last:border-b-0">
      <dt className="text-sm text-muted">{label}</dt>
      <dd className={`text-sm font-semibold ${bad ? "text-red-700" : "text-ink"}`}>{value}</dd>
    </div>
  );
}

async function SystemCheck() {
  const me = await requireUser({ next: authRoutes.adminSystem, staff: true, module: "audit" });
  const data = await backendGet<Snapshot>("/api/admin/system/status");
  if (!data) return null;
  const c = data.checks;
  const pending = Object.values(c.pending_audits).reduce((a, b) => a + b, 0);

  return (
    <AdminFrame me={me} section="audit" title="System check"
      header={<div className="mt-3 text-sm"><Link href={authRoutes.adminAuditLogs} className="font-semibold text-brand-800 hover:underline">Audit log</Link></div>}>
      {data.status === "ok" ? (
        <Notice tone="info" title="Everything checked is working">Checked {formatDateTime(data.checked_at)}.</Notice>
      ) : (
        <Notice tone="caution" title={`${data.problems.length} problem(s) need attention`}>
          <ul className="mt-2 list-disc space-y-1 pl-5">
            {data.problems.map((p) => <li key={p}>{p}</li>)}
          </ul>
        </Notice>
      )}
      <dl className="mt-6 max-w-2xl rounded-3xl border border-line bg-white px-5 shadow-[var(--shadow-card)]">
        <Row label="Database" value={c.database.topology} bad={!c.database.ok} />
        <Row label="Maintenance worker, last completed run"
          value={c.worker.last_ok_at ? `${formatDateTime(c.worker.last_ok_at)} (${c.worker.minutes_since_ok} min ago)` : "No run recorded"}
          bad={c.worker.stale || c.worker.last_run_ok === false} />
        <Row label="Follow-ups failed / overdue / stuck" value={`${c.follow_ups.failed} / ${c.follow_ups.overdue} / ${c.follow_ups.stuck}`}
          bad={c.follow_ups.failed + c.follow_ups.overdue + c.follow_ups.stuck > 0} />
        <Row label="Changes waiting for their audit record" value={String(pending)} bad={pending > 0} />
        <Row label="Incomplete payment / dispatch intents" value={`${c.intents.payments} / ${c.intents.dispatches}`}
          bad={c.intents.payments + c.intents.dispatches > 0} />
        {c.malware_scanner && <Row label="Malware scanner" value={c.malware_scanner.ok ? "Answering" : "Not answering"} bad={!c.malware_scanner.ok} />}
      </dl>
      <p className="mt-4 max-w-2xl text-sm text-muted">
        The maintenance worker runs this check after each run and notifies audit viewers when something needs a person. What to do
        for each problem is in docs/MONITORING.md.
      </p>
    </AdminFrame>
  );
}
