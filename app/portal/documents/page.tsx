import { Download } from "lucide-react";
import type { Metadata } from "next";
import { redirect } from "next/navigation";
import { Suspense } from "react";

import { BuyerFrame, SimpleTable } from "@/components/admin/Kit";
import { expiryText } from "@/components/compliance/Parts";
import { PageSkeleton } from "@/components/layout/PageSkeleton";
import { Notice } from "@/components/ui/Notice";
import { authRoutes } from "@/lib/auth/options";
import { backendGet } from "@/lib/auth/server";
import { docTypeLabel, fileSize, ownerLabels, type ControlledDocument } from "@/lib/compliance/labels";
import { formatDate } from "@/lib/portal/labels";
import { requirePortal } from "@/lib/portal/server";

export const metadata: Metadata = { title: "Documents", robots: { index: false, follow: false } };

export default function DocumentsPage() {
  return (
    <Suspense fallback={<PageSkeleton label="Loading your documents…" />}>
      <Documents />
    </Suspense>
  );
}

async function Documents() {
  const { me, denied } = await requirePortal(authRoutes.documents);
  if (me.user.is_staff) redirect(authRoutes.adminDocuments);
  const data = denied ? null : await backendGet<{ items: ControlledDocument[] }>("/api/portal/documents");
  return (
    <BuyerFrame me={me} section="documents" title="Documents" denied={denied}>
      {data ? (
        <>
          <Notice className="mb-6">
            Documents our team has shared with your company for your orders, shipments and payments. Only the current version of each is shown.
            Downloads are recorded for security.
          </Notice>
          <SimpleTable rows={data.items} minWidth={680} caption={`Documents shared with your company, ${data.items.length} in total`} empty="No documents have been shared with you yet."
            columns={[
              { header: "Document", cell: (d) => <><span className="font-semibold text-ink">{d.title}</span><span className="block text-xs text-muted">{docTypeLabel(d.document_type)}{d.reference_number ? ` · ${d.reference_number}` : ""}</span></> },
              { header: "For", cell: (d) => <>{d.owner.label ?? "Your company"}<span className="block text-xs text-muted">{ownerLabels[d.owner.type]}</span></> },
              { header: "Expiry", cell: (d) => <span className={d.expired ? "font-semibold text-red-800" : ""}>{expiryText(d)}</span> },
              { header: "Shared", cell: (d) => formatDate(d.uploaded_at) },
              { header: "", align: "right", cell: (d) => (
                <a href={`/api/portal/documents/${d.id}/file`} className="inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 font-semibold text-brand-800 hover:bg-mist">
                  <Download className="h-4 w-4" aria-hidden="true" />Download<span className="sr-only"> {d.title}</span>
                  <span className="text-xs font-normal text-muted">{fileSize(d.size)}</span>
                </a>
              ) },
            ]} />
        </>
      ) : null}
    </BuyerFrame>
  );
}
