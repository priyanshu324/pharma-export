import type { Metadata } from "next";
import Link from "next/link";
import { Suspense } from "react";

import { ApiForm } from "@/components/admin/ApiForm";
import { AdminFrame, FilterChips, Pager, SimpleTable, pageOf, pick } from "@/components/admin/Kit";
import { PageSkeleton } from "@/components/layout/PageSkeleton";
import { StatusPill } from "@/components/rfq/Display";
import { Notice } from "@/components/ui/Notice";
import { can } from "@/lib/auth/capabilities";
import { authRoutes } from "@/lib/auth/options";
import { backendGet, requireUser } from "@/lib/auth/server";
import { eligibilityLabels, eligibilityTone, profileLabels, registrationLabels } from "@/lib/compliance/labels";
import { verificationLabels } from "@/lib/ops/labels";
import { formatDate } from "@/lib/portal/labels";

export const metadata: Metadata = { title: "Eligibility matrix", robots: { index: false, follow: false } };
export const instant = false;

type Cell = { country_code: string; record_id: string | null; status: string; registration_status: string | null; valid_until: string | null; rules_changed: boolean };
type Row = {
  product: { id: string; name: string; strength: string | null; dosage_form: string | null; status: string | null };
  manufacturer: { id: string; name: string | null; verification: string } | null;
  cells: Cell[];
};
type Matrix = {
  countries: { code: string; name: string; verification_status: string }[];
  items: Row[]; total: number; page: number; pages: number; counts: Record<string, Record<string, number>>; can_manage: boolean;
};

export default function EligibilityPage({ searchParams }: PageProps<"/admin/compliance/eligibility">) {
  return (
    <Suspense fallback={<PageSkeleton label="Loading the eligibility matrix…" />}>
      <EligibilityView searchParams={searchParams} />
    </Suspense>
  );
}

async function EligibilityView({ searchParams }: { searchParams: PageProps<"/admin/compliance/eligibility">["searchParams"] }) {
  const sp = await searchParams;
  const me = await requireUser({ next: authRoutes.adminEligibility, staff: true, module: "eligibility" });
  const country = pick(sp.country).toUpperCase();
  const status = pick(sp.status);
  const q = pick(sp.q);
  const page = pageOf(sp.page);
  const query = new URLSearchParams({ page: String(page), page_size: "25" });
  if (/^[A-Z]{2}$/.test(country)) query.set("country", country);
  if (status && country) query.set("status", status);
  if (q) query.set("q", q);
  const m = await backendGet<Matrix>(`/api/admin/compliance/eligibility?${query}`);
  if (!m) return null;
  const extra = { country, q };
  const href = (p: number) => `${authRoutes.adminEligibility}?${new URLSearchParams({ ...extra, ...(status ? { status } : {}), page: String(p) })}`;
  const selected = m.countries.find((c) => c.code === country);

  return (
    <AdminFrame me={me} section="compliance" eyebrow="Regulatory compliance" title="Product–country eligibility"
      header={<div className="mt-4 text-sm"><Link href={authRoutes.adminCompliance} className="font-semibold text-brand-800 hover:underline">Country profiles</Link></div>}>
      <div className="space-y-6">
        <Notice tone="info">
          Each cell records a compliance reviewer&apos;s decision for one product and destination. It is not a legal approval: quotations and orders
          for a product stay blocked until its cell is approved, the country profile is verified and every mandatory document is verified and current.
        </Notice>

        <div className="flex flex-wrap items-end justify-between gap-4">
          <div className="space-y-3">
            <FilterChips base={authRoutes.adminEligibility} param="country" current={country} extra={{ q }}
              options={[{ value: "", label: "All destinations" }, ...m.countries.map((c) => ({ value: c.code, label: c.name }))]} />
            {selected ? (
              <FilterChips base={authRoutes.adminEligibility} param="status" current={status} extra={{ country, q }}
                options={[{ value: "", label: `Any status in ${selected.name}` }, ...Object.entries(eligibilityLabels).map(([value, label]) => ({ value, label, count: value === "not_reviewed" ? undefined : m.counts[country]?.[value] ?? 0 }))]} />
            ) : null}
          </div>
          <form action={authRoutes.adminEligibility} className="flex gap-2">
            {country ? <input type="hidden" name="country" value={country} /> : null}
            {status ? <input type="hidden" name="status" value={status} /> : null}
            <label htmlFor="eligibility-q" className="sr-only">Search products</label>
            <input id="eligibility-q" name="q" defaultValue={q} placeholder="Search product or generic name" maxLength={100}
              className="h-10 w-64 rounded-xl border border-line bg-white px-3 text-sm text-ink" />
            <button type="submit" className="h-10 rounded-xl bg-brand-800 px-4 text-sm font-semibold text-white hover:bg-brand-900">Search</button>
          </form>
        </div>

        <SimpleTable rows={m.items} minWidth={360 + m.countries.length * 220} caption="Eligibility by product and destination" empty="No products match."
          columns={[
            { header: "Product", cell: (r) => (
              <>
                <Link href={`${authRoutes.adminProducts}/${r.product.id}`} className="font-semibold text-brand-800 underline-offset-2 hover:underline">{r.product.name}</Link>
                <span className="block text-xs text-muted">{[r.product.strength, r.product.dosage_form].filter(Boolean).join(" · ")}</span>
              </>
            ) },
            { header: "Manufacturer", cell: (r) => r.manufacturer ? (
              <>
                <Link href={`${authRoutes.adminManufacturers}/${r.manufacturer.id}`} className="text-brand-800 hover:underline">{r.manufacturer.name}</Link>
                <span className={`block text-xs ${r.manufacturer.verification === "verified" ? "text-muted" : "font-semibold text-red-800"}`}>{verificationLabels[r.manufacturer.verification] ?? r.manufacturer.verification}</span>
              </>
            ) : "—" },
            ...m.countries.map((c) => ({
              header: `${c.name}${c.verification_status === "verified" ? "" : ` (${profileLabels[c.verification_status]?.toLowerCase()})`}`,
              cell: (r: Row) => {
                const cell = r.cells.find((x) => x.country_code === c.code);
                if (!cell) return "—";
                if (cell.record_id)
                  return (
                    <Link href={`${authRoutes.adminEligibility}/${cell.record_id}`} className="group block">
                      <StatusPill label={eligibilityLabels[cell.status] ?? cell.status} tone={cell.rules_changed ? "danger" : eligibilityTone(cell.status)} />
                      <span className="mt-1 block text-xs text-muted group-hover:underline">
                        {cell.rules_changed ? "Rules changed, review again" : cell.valid_until ? `Review by ${formatDate(cell.valid_until)}` : registrationLabels[cell.registration_status ?? ""] ?? "Open"}
                      </span>
                    </Link>
                  );
                return can(me, "eligibility", "create") ? (
                  <ApiForm endpoint="/api/admin/compliance/eligibility" extra={{ product_id: r.product.id, country_code: c.code }} fields={[]}
                    submitLabel="Start review" variant="secondary" redirectTo={`${authRoutes.adminEligibility}/{id}`} idFrom="record.id" />
                ) : <StatusPill label={eligibilityLabels.not_reviewed} tone="muted" />;
              },
            })),
          ]} />
        <Pager page={m.page} pages={m.pages} href={href} />
      </div>
    </AdminFrame>
  );
}
