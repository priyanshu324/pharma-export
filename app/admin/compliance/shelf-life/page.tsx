import type { Metadata } from "next";
import Link from "next/link";
import { Suspense } from "react";

import { Panel } from "@/components/account/PortalHeader";
import { ApiForm } from "@/components/admin/ApiForm";
import { AdminFrame, SimpleTable } from "@/components/admin/Kit";
import { PageSkeleton } from "@/components/layout/PageSkeleton";
import { StatusPill } from "@/components/rfq/Display";
import { Notice } from "@/components/ui/Notice";
import { authRoutes } from "@/lib/auth/options";
import { backendGet, requireUser } from "@/lib/auth/server";
import { formatDate } from "@/lib/portal/labels";
import type { Tone } from "@/lib/rfq/labels";

export const metadata: Metadata = { title: "Minimum shelf life", robots: { index: false, follow: false } };
export const instant = false;

type Person = { id: string; name: string | null } | null;
type Rule = {
  id: string; market: string; scope: "market" | "category" | "product"; product_id: string | null; product: string | null;
  therapeutic_category: string | null; min_remaining_days: number; basis: string; effective_from: string;
  status: "proposed" | "approved" | "rejected" | "retired"; proposed_by: Person; proposed_at: string; decided_by: Person;
  decided_at: string | null; decision_note: string | null; version: number;
};
type Listing = {
  items: Rule[]; market_rule_in_place: Record<string, boolean>; markets: string[]; products: { id: string; name: string }[];
  therapeutic_categories: string[]; can_manage: boolean; me: string;
};

const STATUS: Record<Rule["status"], { label: string; tone: Tone }> = {
  proposed: { label: "Awaiting second review", tone: "action" },
  approved: { label: "Approved", tone: "success" },
  rejected: { label: "Rejected", tone: "danger" },
  retired: { label: "Retired", tone: "muted" },
};

const SCOPE: Record<Rule["scope"], string> = { market: "All products", category: "Therapeutic category", product: "One product" };

export default function ShelfLifePage() {
  return (
    <Suspense fallback={<PageSkeleton label="Loading shelf-life rules…" />}>
      <ShelfLifeView />
    </Suspense>
  );
}

function covers(r: Rule): string {
  if (r.scope === "product") return r.product ?? "Product";
  if (r.scope === "category") return r.therapeutic_category ?? "Category";
  return "All products";
}

async function ShelfLifeView() {
  const me = await requireUser({ next: `${authRoutes.adminCompliance}/shelf-life`, staff: true, module: "compliance" });
  const data = await backendGet<Listing>("/api/admin/compliance/shelf-life-rules");
  const rules = data?.items ?? [];
  const unconfigured = Object.entries(data?.market_rule_in_place ?? {}).filter(([, ok]) => !ok).map(([m]) => m);
  const proposed = rules.filter((r) => r.status === "proposed");
  return (
    <AdminFrame me={me} section="compliance" eyebrow="Regulatory compliance" title="Minimum remaining shelf life"
      header={<div className="mt-4 text-sm"><Link href={authRoutes.adminCompliance} className="font-semibold text-brand-800 hover:underline">Country profiles</Link></div>}>
      <div className="space-y-6">
        <Notice tone="info" title="Thresholds come from the regulatory requirement, not from this system">
          Each rule records the minimum number of days a batch must still have before expiry on the day it is dispatched to a market. A rule counts only
          after a second compliance reviewer approves it. The most specific approved rule applies (one product, then its therapeutic category, then the
          whole market). Where no approved rule exists, stock can be reserved but dispatch is blocked until compliance approves one.
        </Notice>
        {unconfigured.length ? (
          <Notice tone="caution" title="Unconfigured">
            No approved rule for all products in {unconfigured.join(", ")}. Dispatches there are blocked unless a product or category rule covers every
            line.
          </Notice>
        ) : null}

        <SimpleTable rows={rules} minWidth={980} caption="Minimum shelf-life rules" empty="No rules yet. Dispatch is blocked for every market until one is approved."
          columns={[
            { header: "Market", cell: (r) => <span className="font-semibold">{r.market}</span> },
            { header: "Applies to", cell: (r) => <>{covers(r)}<span className="block text-xs text-muted">{SCOPE[r.scope]}</span></> },
            { header: "Minimum days left", cell: (r) => <span className="tabular-nums">{r.min_remaining_days}</span> },
            { header: "Effective from", cell: (r) => formatDate(r.effective_from) },
            { header: "Basis", cell: (r) => <span className="text-xs text-muted">{r.basis}</span> },
            { header: "Status", cell: (r) => (
              <>
                <StatusPill label={STATUS[r.status].label} tone={STATUS[r.status].tone} />
                <span className="block text-xs text-muted">
                  Proposed by {r.proposed_by?.name ?? "—"}{r.decided_by ? ` · decided by ${r.decided_by.name ?? "—"}` : ""}
                </span>
              </>
            ) },
          ]} />

        {data?.can_manage && proposed.length ? (
          <Panel title="Decide proposed rules" id="decide" description="You cannot decide a rule you proposed yourself.">
            <div className="space-y-6">
              {proposed.map((r) => (
                <div key={r.id} className="rounded-2xl border border-line p-4">
                  <p className="text-sm font-semibold">{r.market} · {covers(r)} · at least {r.min_remaining_days} days</p>
                  <p className="mt-1 text-xs text-muted">{r.basis}</p>
                  {r.proposed_by?.id === data.me ? (
                    <p role="note" className="mt-3 text-sm text-amber-950">You proposed this rule, so another compliance reviewer has to decide it.</p>
                  ) : (
                    <div className="mt-3 grid gap-4 lg:grid-cols-2">
                      <ApiForm endpoint={`/api/admin/compliance/shelf-life-rules/${r.id}/decision`} extra={{ version: r.version, decision: "approve" }}
                        submitLabel="Approve rule" success="Rule approved." confirm="Approve this rule? Dispatch checks will use it from its effective date."
                        fields={[{ name: "note", label: "What you checked it against", type: "textarea", wide: true }]} />
                      <ApiForm endpoint={`/api/admin/compliance/shelf-life-rules/${r.id}/decision`} extra={{ version: r.version, decision: "reject" }}
                        variant="secondary" submitLabel="Reject rule" success="Rule rejected."
                        fields={[{ name: "note", label: "Why it is rejected", type: "textarea", wide: true }]} />
                    </div>
                  )}
                </div>
              ))}
            </div>
          </Panel>
        ) : null}

        {data?.can_manage ? (
          <Panel title="Propose a rule" id="propose" description="Enter the threshold exactly as the requirement states it, and cite the requirement and its source.">
            <ApiForm endpoint="/api/admin/compliance/shelf-life-rules" submitLabel="Propose rule" success="Rule proposed. Another reviewer must approve it."
              fields={[
                { name: "market", label: "Market", type: "select", options: (data.markets ?? []).map((m) => ({ value: m, label: m })) },
                { name: "scope", label: "Applies to", type: "select", options: Object.entries(SCOPE).map(([value, label]) => ({ value, label })) },
                { name: "product_id", label: "Product (one-product rules only)", type: "select", optional: true,
                  options: data.products.map((p) => ({ value: p.id, label: p.name })) },
                { name: "therapeutic_category", label: "Therapeutic category (category rules only)", type: "select", optional: true,
                  options: data.therapeutic_categories.map((c) => ({ value: c, label: c })) },
                { name: "min_remaining_days", label: "Minimum days before expiry at dispatch", type: "int" },
                { name: "effective_from", label: "Effective from", type: "date" },
                { name: "basis", label: "Regulatory basis and source", type: "textarea", wide: true },
              ]} />
          </Panel>
        ) : null}

        {data?.can_manage && rules.some((r) => r.status === "approved") ? (
          <Panel title="Retire a rule" id="retire" description="Retiring makes dispatch stricter: without another approved rule, the products it covered are unconfigured again.">
            <div className="space-y-4">
              {rules.filter((r) => r.status === "approved").map((r) => (
                <ApiForm key={r.id} endpoint={`/api/admin/compliance/shelf-life-rules/${r.id}/retire`} extra={{ version: r.version }} variant="danger"
                  submitLabel={`Retire ${r.market} · ${covers(r)}`} success="Rule retired." confirm="Retire this rule? Affected dispatches will be blocked until a replacement is approved."
                  fields={[{ name: "reason", label: `Reason for retiring the ${r.market} rule for ${covers(r).toLowerCase()}`, type: "textarea", wide: true }]} />
              ))}
            </div>
          </Panel>
        ) : null}
      </div>
    </AdminFrame>
  );
}
