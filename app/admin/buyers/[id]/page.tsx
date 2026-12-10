import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { ArrowLeft, Download, FileText } from "lucide-react";
import { Suspense } from "react";

import { DetailList, Panel, PortalHeader } from "@/components/account/PortalHeader";
import { ApiForm } from "@/components/admin/ApiForm";
import { DecisionPanel } from "@/components/admin/DecisionPanel";
import { StatusBadge } from "@/components/auth/StatusBadge";
import { PageSkeleton } from "@/components/layout/PageSkeleton";
import { Container } from "@/components/ui/Container";
import { Notice } from "@/components/ui/Notice";
import { can } from "@/lib/auth/capabilities";
import { authRoutes, businessCategories, productInterests, roleLabels, statusLabels, verificationDocumentTypes } from "@/lib/auth/options";
import { BackendError, backendGet, requireUser } from "@/lib/auth/server";
import { adminTabs } from "@/lib/portal/server";
import type { AdminBuyerDetail, AuditEntry, Role } from "@/lib/auth/types";

export const metadata: Metadata = { title: "Buyer application", robots: { index: false, follow: false } };

/**
 * Signed-in staff page with an id known only at request time: nothing here can
 * be prerendered, so it renders on the server per request (blocking route).
 */
export const instant = false;

const dateTime = new Intl.DateTimeFormat("en-GB", { dateStyle: "medium", timeStyle: "short" });

function formatBytes(bytes: number) {
  return bytes < 1024 * 1024 ? `${Math.max(1, Math.round(bytes / 1024))} KB` : `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export default function BuyerPage({ params }: PageProps<"/admin/buyers/[id]">) {
  return (
    <Suspense fallback={<PageSkeleton label="Loading the application…" />}>
      <Buyer params={params} />
    </Suspense>
  );
}

async function Buyer({ params }: { params: PageProps<"/admin/buyers/[id]">["params"] }) {
  const { id } = await params;
  const me = await requireUser({ next: `${authRoutes.adminBuyers}/${id}`, staff: true, module: "buyers" });
  let detail: AdminBuyerDetail | null;
  try {
    detail = await backendGet<AdminBuyerDetail>(`/api/admin/buyers/${encodeURIComponent(id)}`);
  } catch (error) {
    if (error instanceof BackendError && error.status === 404) notFound();
    throw error;
  }
  if (!detail) notFound();
  const canAudit = can(me, "audit", "view");
  const audit = canAudit ? await backendGet<{ items: AuditEntry[] }>(`/api/admin/buyers/${encodeURIComponent(id)}/audit`) : null;
  const { organization: org, users, documents, allowed_actions } = detail;
  const a = org.address;

  return (
    <>
      <PortalHeader
        me={me}
        eyebrow="Buyer application"
        title={org.legal_name}
        tabs={adminTabs(me, "buyers")}
      >
        <div className="mt-4 flex flex-wrap items-center gap-3 text-sm">
          <StatusBadge status={org.status} />
          {org.submitted_at ? <span className="text-muted">Submitted {dateTime.format(new Date(org.submitted_at))}</span> : null}
          {org.decided_by ? <span className="text-muted">· Last decision by {org.decided_by}</span> : null}
        </div>
      </PortalHeader>

      <Container className="py-8 sm:py-12">
        <Link href={authRoutes.adminBuyers} className="inline-flex items-center gap-1.5 text-sm font-semibold text-brand-800 underline-offset-2 hover:underline">
          <ArrowLeft className="h-4 w-4" aria-hidden="true" /> Back to the queue
        </Link>
        <div className="mt-6 grid gap-6 lg:grid-cols-12">
          <div className="min-w-0 space-y-6 lg:col-span-7 xl:col-span-8">
            <Panel title="Company information" id="company">
              <DetailList
                rows={[
                  ["Legal name", org.legal_name],
                  ["Country", org.country === "Other" ? `${org.country_other} (other)` : org.country],
                  ["Business address", [a.line1, a.line2, a.city, a.region, a.postal_code].filter(Boolean).join(", ")],
                  ["Registration number", org.registration_number],
                  ["Tax identification", org.tax_id ?? "Not provided"],
                  [
                    "Importer licence",
                    org.importer_licence
                      ? [
                          org.importer_licence.number,
                          org.importer_licence.issuing_authority,
                          org.importer_licence.expiry_date && `expires ${org.importer_licence.expiry_date}`,
                        ]
                          .filter(Boolean)
                          .join(" · ")
                      : "Not provided",
                  ],
                  ["Business category", businessCategories[org.business_category] ?? org.business_category],
                  ["Product interests", org.product_interests.map((p) => productInterests[p] ?? p).join(", ")],
                ]}
              />
            </Panel>

            <Panel title="Company users" id="users">
              <ul className="divide-y divide-line text-sm">
                {users.map((u) => (
                  <li key={u.id} className="flex flex-col gap-1 py-3 first:pt-0 last:pb-0 sm:flex-row sm:justify-between">
                    <span className="min-w-0">
                      <span className="block font-semibold text-ink">{u.full_name}</span>
                      <span className="block break-words text-muted">
                        {u.email} · {u.phone ?? "no phone"}
                      </span>
                    </span>
                    <span className="shrink-0 text-muted sm:text-right">
                      {roleLabels[u.role]}
                      <span className={`block ${u.email_verified ? "text-emerald-800" : "text-amber-800"}`}>
                        {u.email_verified ? "Email confirmed" : "Email not confirmed"}
                      </span>
                    </span>
                  </li>
                ))}
              </ul>
            </Panel>

            <Panel title="Supporting documents" id="documents">
              {documents === null ? (
                <Notice>Your role cannot open buyer documents. Compliance administrators review them.</Notice>
              ) : documents.length ? (
                <ul className="divide-y divide-line rounded-2xl border border-line">
                  {documents.map((doc) => (
                    <li key={doc.id} className="flex items-center justify-between gap-3 p-3.5 text-sm">
                      <span className="flex min-w-0 items-center gap-3">
                        <FileText className="h-5 w-5 shrink-0 text-brand-800" aria-hidden="true" />
                        <span className="min-w-0">
                          <span className="block truncate font-semibold text-ink">{doc.filename}</span>
                          <span className="block text-xs text-muted">
                            {verificationDocumentTypes[doc.document_type] ?? doc.document_type} · {formatBytes(doc.size)} ·{" "}
                            {dateTime.format(new Date(doc.uploaded_at))}
                          </span>
                        </span>
                      </span>
                      <a
                        href={`/api/admin/buyers/${org.id}/documents/${doc.id}`}
                        className="inline-flex shrink-0 items-center gap-1.5 rounded-lg px-2.5 py-1.5 font-semibold text-brand-800 hover:bg-mist"
                      >
                        <Download className="h-4 w-4" aria-hidden="true" />
                        Download<span className="sr-only"> {doc.filename}</span>
                      </a>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="text-sm text-muted">No documents uploaded.</p>
              )}
              {documents?.length ? <p className="mt-3 text-xs text-muted">Downloads are recorded in the audit trail.</p> : null}
            </Panel>

            {audit ? (
              <Panel title="Audit trail" id="audit" description="Uploads, downloads and decisions on this company file.">
                <ol className="space-y-3 text-sm">
                  {audit.items.map((entry) => (
                    <li key={entry.id} className="flex gap-3">
                      <span className="mt-1.5 h-2 w-2 shrink-0 rounded-full bg-accent-500" aria-hidden="true" />
                      <span className="min-w-0">
                        <span className="font-semibold text-ink">{entry.action}</span>
                        <span className="text-muted">
                          {" "}
                          · {dateTime.format(new Date(entry.created_at))}
                          {entry.actor ? ` · ${entry.actor.name ?? "user"} (${roleLabels[entry.actor.role as Role] ?? entry.actor.role})` : ""}
                        </span>
                        {typeof entry.metadata.note === "string" ? <span className="block break-words text-ink">“{entry.metadata.note}”</span> : null}
                      </span>
                    </li>
                  ))}
                </ol>
              </Panel>
            ) : null}
          </div>

          <aside className="min-w-0 space-y-6 lg:col-span-5 xl:col-span-4" aria-label="Review">
            <Panel title="Review decision" id="decision">
              {allowed_actions.length ? (
                <DecisionPanel organizationId={org.id} actions={allowed_actions} />
              ) : (
                <Notice>
                  {can(me, "buyers", "approve")
                    ? `No decision is available for an application that is ${statusLabels[org.status].toLowerCase()}.`
                    : "Your role can view this application but not change it."}
                </Notice>
              )}
              {org.note ? (
                <div className="mt-5 rounded-2xl bg-surface p-4 text-sm">
                  <p className="font-semibold text-brand-900">Current message to the buyer</p>
                  <p className="mt-1 whitespace-pre-line break-words text-ink">{org.note}</p>
                </div>
              ) : null}
            </Panel>

            {can(me, "buyers", "approve") && ["pending", "info_requested", "approved"].includes(org.status) ? (
              <Panel title="Correct company details" id="correct"
                description="Fix a typo, with a reason. Fill in only what changes; empty fields stay as they are. A new legal name, registration number or importer licence sends an approved company back to review. Existing orders and quotations keep the details they were made with.">
                <ApiForm endpoint={`/api/admin/buyers/${org.id}/correct`} submitLabel="Correct details" variant="secondary"
                  success="Company details corrected. The buyer has been told."
                  confirm="Correct this company's details? The change and your reason are recorded and shown to the buyer."
                  fields={[
                    { name: "legal_name", label: "Legal name", optional: true, placeholder: org.legal_name, wide: true },
                    { name: "registration_number", label: "Registration number", optional: true },
                    { name: "tax_id", label: "Tax ID", optional: true },
                    { name: "importer_licence_number", label: "Importer licence number", optional: true },
                    { name: "importer_licence_authority", label: "Licence issuing authority", optional: true },
                    { name: "importer_licence_expiry", label: "Licence expiry", type: "date", optional: true },
                    { name: "clear", label: "Remove", type: "multiselect", optional: true, wide: true,
                      options: [{ value: "tax_id", label: "Tax ID" }, { value: "importer_licence", label: "Importer licence" }] },
                    { name: "reason", label: "Reason for the correction", type: "textarea", wide: true },
                  ]} />
                <div className="mt-6 border-t border-line pt-5">
                  <p className="text-sm font-semibold text-brand-900">Correct the address</p>
                  <ApiForm endpoint={`/api/admin/buyers/${org.id}/correct`} submitLabel="Correct address" variant="secondary"
                    success="Address corrected. The buyer has been told."
                    confirm="Replace this company's address? The change and your reason are recorded and shown to the buyer."
                    fields={[
                      { name: "address.line1", label: "Address line 1", defaultValue: a.line1, wide: true },
                      { name: "address.line2", label: "Address line 2", optional: true, defaultValue: a.line2 ?? "", wide: true },
                      { name: "address.city", label: "City", defaultValue: a.city },
                      { name: "address.region", label: "Region", optional: true, defaultValue: a.region ?? "" },
                      { name: "address.postal_code", label: "Postal code", optional: true, defaultValue: a.postal_code ?? "" },
                      { name: "reason", label: "Reason for the correction", type: "textarea", wide: true },
                    ]} />
                </div>
              </Panel>
            ) : null}

            <Panel title="Status history" id="history">
              <ol className="space-y-4 text-sm">
                {org.history.map((h, i) => (
                  <li key={`${h.at}-${i}`}>
                    <StatusBadge status={h.status} />
                    <span className="mt-1 block text-muted">
                      {dateTime.format(new Date(h.at))}
                      {h.actor ? ` · ${h.actor}` : ""}
                    </span>
                    {h.note ? <span className="mt-1 block break-words text-ink">“{h.note}”</span> : null}
                  </li>
                ))}
              </ol>
            </Panel>
          </aside>
        </div>
      </Container>
    </>
  );
}
