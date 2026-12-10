import type { Metadata } from "next";
import Link from "next/link";
import { redirect } from "next/navigation";
import { ArrowLeft } from "lucide-react";
import { Suspense } from "react";

import { PortalHeader } from "@/components/account/PortalHeader";
import { PageSkeleton } from "@/components/layout/PageSkeleton";
import { PortalLocked } from "@/components/portal/PortalLocked";
import { RfqForm } from "@/components/rfq/RfqForm";
import { Container } from "@/components/ui/Container";
import { authRoutes } from "@/lib/auth/options";
import { backendGet } from "@/lib/auth/server";
import { portalTabs, requirePortal } from "@/lib/portal/server";
import type { RfqFormOptions } from "@/lib/rfq/types";

export const metadata: Metadata = { title: "New request for quotation", robots: { index: false, follow: false } };

export default function NewRfqPage({ searchParams }: PageProps<"/portal/rfq/new">) {
  return (
    <Suspense fallback={<PageSkeleton label="Loading the request form…" />}>
      <NewRfq searchParams={searchParams} />
    </Suspense>
  );
}

async function NewRfq({ searchParams }: { searchParams: PageProps<"/portal/rfq/new">["searchParams"] }) {
  const params = await searchParams;
  const raw = Array.isArray(params.product) ? params.product[0] : params.product;
  const product = raw && /^[0-9a-f]{24}$/.test(raw) ? raw : undefined;
  const { me, denied } = await requirePortal(product ? `${authRoutes.rfqNew}?product=${product}` : authRoutes.rfqNew);
  if (me.user.is_staff) redirect(authRoutes.adminRfqs);

  let options: RfqFormOptions | null = null;
  if (!denied) {
    options = await backendGet<RfqFormOptions>("/api/portal/rfq-form");
    // A product chosen from the catalogue may only be offered for another market: open the form there.
    if (product && options && !options.products.some((p) => p.id === product)) {
      const first = options;
      for (const market of first.markets.filter((m) => m !== first.destination)) {
        const other = await backendGet<RfqFormOptions>(`/api/portal/rfq-form?destination=${encodeURIComponent(market)}`);
        if (other?.products.some((p) => p.id === product)) {
          options = other;
          break;
        }
      }
    }
  }

  return (
    <>
      <PortalHeader me={me} eyebrow="Buyer portal" title="New request for quotation" tabs={portalTabs(me, "rfqs")} />
      <Container className="py-8 sm:py-12">
        <Link href={authRoutes.rfqs} className="inline-flex items-center gap-1.5 text-sm font-semibold text-brand-800 underline-offset-2 hover:underline">
          <ArrowLeft className="h-4 w-4" aria-hidden="true" /> Back to my RFQs
        </Link>
        <div className="mt-6 max-w-4xl">
          {denied || !options ? <PortalLocked me={me} message={denied ?? "The request form is not available."} /> : <RfqForm initial={options} preselect={product} />}
        </div>
      </Container>
    </>
  );
}
