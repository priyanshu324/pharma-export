import type { Metadata } from "next";
import Link from "next/link";
import { Suspense } from "react";

import { Panel } from "@/components/account/PortalHeader";
import { ApiForm } from "@/components/admin/ApiForm";
import { AdminFrame } from "@/components/admin/Kit";
import { PageSkeleton } from "@/components/layout/PageSkeleton";
import { authRoutes } from "@/lib/auth/options";
import { backendGet, requireUser } from "@/lib/auth/server";
import { enquiryFields } from "@/lib/ops/forms";

export const metadata: Metadata = { title: "New enquiry", robots: { index: false, follow: false } };

export default function NewEnquiryPage() {
  return (
    <Suspense fallback={<PageSkeleton label="Loading enquiry form…" />}>
      <CreateEnquiry />
    </Suspense>
  );
}

async function CreateEnquiry() {
  const me = await requireUser({
    next: authRoutes.adminEnquiriesNew,
    staff: true,
    permissions: ["enquiries:create"],
    module: "enquiries",
  });
  const perms = new Set(me.user.permissions);
  const canAssign = perms.has("enquiries:assign");
  const canStatus = perms.has("enquiries:change_status");
  const canPriority = perms.has("enquiries:change_priority");
  const people = canAssign
    ? (await backendGet<{ items: { id: string; name: string }[] }>("/api/admin/enquiries/assignees"))?.items ?? []
    : [];

  return (
    <AdminFrame
      me={me}
      section="enquiries"
      title="Create enquiry"
      header={
        <div className="mt-3 text-sm">
          <Link href={authRoutes.adminEnquiries} className="font-semibold text-brand-800 hover:underline">
            Back to enquiries
          </Link>
        </div>
      }
    >
      <div className="max-w-3xl">
        <Panel title="Enquiry details" id="create-enquiry" description="Log a customer or partner enquiry received by phone, email, or in person.">
          <ApiForm
            endpoint="/api/admin/enquiries"
            submitLabel="Create enquiry"
            success="Enquiry created."
            redirectTo={`${authRoutes.adminEnquiries}/{id}`}
            idFrom="enquiry.id"
            fields={enquiryFields({}, {
              mode: "create",
              assignees: people.map((p) => ({ value: p.id, label: p.id === me.user.id ? `${p.name} (you)` : p.name })),
              canAssign,
              canStatus,
              canPriority,
            })}
          />
        </Panel>
      </div>
    </AdminFrame>
  );
}
