import type { Metadata } from "next";
import Link from "next/link";
import { ArrowRight, Download, FileText } from "lucide-react";
import { Suspense } from "react";

import { DocumentUpload, ResubmitPanel, SessionsPanel } from "@/components/account/AccountActions";
import { MfaPanel } from "@/components/account/MfaPanel";
import { DetailList, Panel, PortalHeader } from "@/components/account/PortalHeader";
import { StatusBadge } from "@/components/auth/StatusBadge";
import { PageSkeleton } from "@/components/layout/PageSkeleton";
import { Container } from "@/components/ui/Container";
import { Notice } from "@/components/ui/Notice";
import { authRoutes, businessCategories, productInterests, statusLabels, verificationDocumentTypes } from "@/lib/auth/options";
import { backendGet, requireUser } from "@/lib/auth/server";
import { portalTabs } from "@/lib/portal/server";
import type { BuyerOrganization, DocumentInfo, Me, VerificationStatus } from "@/lib/auth/types";
import { routes } from "@/lib/site";

export const metadata: Metadata = { title: "My account", robots: { index: false, follow: false } };

const date = new Intl.DateTimeFormat("en-GB", { dateStyle: "medium" });
const dateTime = new Intl.DateTimeFormat("en-GB", { dateStyle: "medium", timeStyle: "short" });

const statusCopy: Record<VerificationStatus, string> = {
  pending: "Our compliance team is reviewing your company details and documents. We will email you as soon as there is a decision.",
  info_requested: "Our compliance team needs more information. Read the message below, add any documents requested, then resubmit.",
  approved: "Your company is verified. You can open the private catalogue.",
  rejected: "We could not approve your company's application. Contact us if you would like to discuss it.",
  suspended: "Access to the private catalogue is currently suspended. Contact us for more information.",
};

export default function AccountPage() {
  return (
    <Suspense fallback={<PageSkeleton label="Loading your account…" />}>
      <Account />
    </Suspense>
  );
}

async function Account() {
  const me = await requireUser({ next: authRoutes.account });
  const file = me.organization
    ? await backendGet<{ organization: BuyerOrganization; documents: DocumentInfo[] }>("/api/buyer/organization")
    : null;

  return (
    <>
      <PortalHeader
        me={me}
        eyebrow={me.user.is_staff ? "Staff account" : "Buyer account"}
        title={`Welcome, ${me.user.full_name.split(" ")[0]}`}
        tabs={portalTabs(me, "account")}
      />
      <Container className="grid gap-6 py-10 sm:py-14 lg:grid-cols-12">
        <div className="min-w-0 space-y-6 lg:col-span-8">
          {file ? <VerificationPanel me={me} org={file.organization} documents={file.documents} /> : null}
          {me.mfa?.setup_required ? (
            <Notice tone="caution" title="Set up two-step sign-in to use the back office">
              Staff accounts need a code from an authenticator app as well as the password. It takes about two minutes.
            </Notice>
          ) : null}
          {me.user.is_staff && me.mfa?.available ? (
            <Panel title="Two-step sign-in" id="mfa" description="A code from an authenticator app on your phone, asked for after your password.">
              <MfaPanel mfa={me.mfa} />
            </Panel>
          ) : null}
          {me.user.is_staff ? (
            <Panel title="Staff tools" id="staff-tools">
              <Link href={authRoutes.admin} className="inline-flex items-center gap-1.5 font-semibold text-brand-800 underline-offset-2 hover:underline">
                Go to the admin area <ArrowRight className="h-4 w-4" aria-hidden="true" />
              </Link>
            </Panel>
          ) : null}
          <Panel title="Signed-in devices" id="devices" description="Sign out any device you do not recognise. Signing out everywhere also signs out this browser.">
            <SessionsPanel />
          </Panel>
        </div>
        <aside className="min-w-0 space-y-6 lg:col-span-4" aria-label="Profile">
          <Panel title="Your profile" id="profile">
            <DetailList rows={[["Name", me.user.full_name], ["Email", me.user.email], ["Email confirmed", me.user.email_verified ? "Yes" : "No"]]} />
          </Panel>
          {file ? <CompanyPanel org={file.organization} /> : null}
        </aside>
      </Container>
    </>
  );
}

function VerificationPanel({ me, org, documents }: { me: Me; org: BuyerOrganization; documents: DocumentInfo[] }) {
  const status = org.verification_status;
  const canManage = me.user.permissions.includes("organization:manage_own");
  const canUpload = canManage && ["pending", "info_requested", "approved"].includes(status);
  return (
    <Panel title="Verification status" id="verification">
      <div className="flex flex-wrap items-center gap-3">
        <StatusBadge status={status} />
        {org.submitted_at ? <span className="text-sm text-muted">Submitted {date.format(new Date(org.submitted_at))}</span> : null}
      </div>
      <p className="mt-4 text-sm leading-relaxed text-ink">{statusCopy[status]}</p>

      {org.message ? (
        <div className="mt-4 rounded-2xl border border-brand-800/15 bg-brand-50 p-4 text-sm">
          <p className="font-semibold text-brand-900">Message from our compliance team</p>
          <p className="mt-1 whitespace-pre-line text-ink">{org.message}</p>
        </div>
      ) : null}

      {status === "approved" ? (
        <Link
          href={authRoutes.catalogue}
          className="mt-5 inline-flex h-12 items-center gap-2 rounded-xl bg-accent-600 px-6 font-semibold text-white shadow-[0_6px_16px_-6px_rgb(11_127_138/0.55)] hover:bg-accent-700"
        >
          Open private catalogue <ArrowRight className="h-4 w-4" aria-hidden="true" />
        </Link>
      ) : null}
      {status === "rejected" || status === "suspended" ? (
        <Link href={routes.contact} className="mt-5 inline-flex items-center gap-1.5 font-semibold text-brand-800 underline-offset-2 hover:underline">
          Contact us <ArrowRight className="h-4 w-4" aria-hidden="true" />
        </Link>
      ) : null}

      <div className="mt-8 border-t border-line pt-6">
        <h3 className="font-semibold text-brand-900">Your documents</h3>
        {documents.length ? (
          <ul className="mt-3 divide-y divide-line rounded-2xl border border-line">
            {documents.map((doc) => (
              <li key={doc.id} className="flex items-center justify-between gap-3 p-3.5 text-sm">
                <span className="flex min-w-0 items-center gap-3">
                  <FileText className="h-5 w-5 shrink-0 text-brand-800" aria-hidden="true" />
                  <span className="min-w-0">
                    <span className="block truncate font-semibold text-ink">{doc.filename}</span>
                    <span className="block text-xs text-muted">
                      {verificationDocumentTypes[doc.document_type] ?? doc.document_type} · uploaded {date.format(new Date(doc.uploaded_at))}
                    </span>
                  </span>
                </span>
                <a
                  href={`/api/buyer/organization/documents/${doc.id}`}
                  className="inline-flex shrink-0 items-center gap-1.5 rounded-lg px-2.5 py-1.5 font-semibold text-brand-800 hover:bg-mist"
                >
                  <Download className="h-4 w-4" aria-hidden="true" />
                  Download<span className="sr-only"> {doc.filename}</span>
                </a>
              </li>
            ))}
          </ul>
        ) : (
          <p className="mt-2 text-sm text-muted">No documents uploaded.</p>
        )}
        {canUpload ? (
          <div className="mt-6">
            <h4 className="text-sm font-semibold text-brand-900">Add a document</h4>
            <div className="mt-3">
              <DocumentUpload />
            </div>
          </div>
        ) : null}
      </div>

      {status === "info_requested" && canManage ? (
        <div className="mt-8 border-t border-line pt-6">
          <h3 className="font-semibold text-brand-900">Ready for another review?</h3>
          <p className="mt-1 text-sm text-muted">Once you have added what was requested, send your application back to our compliance team.</p>
          <div className="mt-4">
            <ResubmitPanel />
          </div>
        </div>
      ) : null}

      {org.history.length ? (
        <details className="mt-8 border-t border-line pt-6 text-sm">
          <summary className="cursor-pointer font-semibold text-brand-900">Application history</summary>
          <ol className="mt-3 space-y-2">
            {[...org.history].reverse().map((h, i) => (
              <li key={`${h.at}-${i}`} className="text-muted">
                <span className="font-medium text-ink">{statusLabels[h.status]}</span> · {dateTime.format(new Date(h.at))}
                {h.note ? <span className="block text-ink">“{h.note}”</span> : null}
              </li>
            ))}
          </ol>
        </details>
      ) : null}

      {!canManage ? <Notice className="mt-6">Your company administrator manages the verification file.</Notice> : null}
    </Panel>
  );
}

function CompanyPanel({ org }: { org: BuyerOrganization }) {
  const a = org.address;
  return (
    <Panel title="Company details" id="company">
      <DetailList
        rows={[
          ["Legal name", org.legal_name],
          ["Country", org.country === "Other" ? org.country_other : org.country],
          ["Address", [a.line1, a.line2, a.city, a.region, a.postal_code].filter(Boolean).join(", ")],
          ["Registration no.", org.registration_number],
          ["Tax ID", org.tax_id ?? "Not provided"],
          [
            "Importer licence",
            org.importer_licence ? [org.importer_licence.number, org.importer_licence.issuing_authority].filter(Boolean).join(" · ") : "Not provided",
          ],
          ["Business category", businessCategories[org.business_category] ?? org.business_category],
          ["Product interests", org.product_interests.map((p) => productInterests[p] ?? p).join(", ")],
        ]}
      />
      <p className="mt-4 text-xs text-muted">To change company details, contact our team so the change can be verified.</p>
    </Panel>
  );
}
