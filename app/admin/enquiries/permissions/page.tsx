import type { Metadata } from "next";
import Link from "next/link";
import { Suspense } from "react";

import { EnquiryPermissionsEditor } from "@/components/admin/EnquiryPermissionsEditor";
import { AdminFrame } from "@/components/admin/Kit";
import { PageSkeleton } from "@/components/layout/PageSkeleton";
import { authRoutes } from "@/lib/auth/options";
import { backendGet, requireUser } from "@/lib/auth/server";
import type { EnquiryPermissionsMatrix } from "@/lib/ops/types";

export const metadata: Metadata = { title: "Enquiry permissions", robots: { index: false, follow: false } };

export default function AdminEnquiryPermissionsPage() {
  return (
    <Suspense fallback={<PageSkeleton label="Loading enquiry permissions…" />}>
      <EnquiryPermissionsView />
    </Suspense>
  );
}

async function EnquiryPermissionsView() {
  const me = await requireUser({
    next: authRoutes.adminEnquiriesPermissions,
    staff: true,
    permissions: ["enquiries:manage_permissions"],
    module: "enquiries",
  });
  const data = await backendGet<EnquiryPermissionsMatrix>("/api/admin/enquiries/permissions");
  if (!data) return null;

  return (
    <AdminFrame
      me={me}
      section="enquiries"
      title="Enquiry permissions"
      header={
        <div className="mt-3 text-sm">
          <Link href={authRoutes.adminEnquiries} className="font-semibold text-brand-800 hover:underline">
            Back to enquiries
          </Link>
        </div>
      }
    >
      <p className="mb-6 max-w-3xl text-sm text-muted">
        Configure independent enquiry permissions by staff role. Changes are enforced immediately on every API endpoint and recorded in the immutable audit log. You cannot grant or revoke permissions outside your own scope.
      </p>
      <EnquiryPermissionsEditor initial={data} />
    </AdminFrame>
  );
}
