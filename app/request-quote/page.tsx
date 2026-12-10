import Link from "next/link";
import { Suspense } from "react";
import { ArrowRight, ListChecks, Lock } from "lucide-react";

import { pageMetadata } from "@/lib/seo";
import { routes } from "@/lib/site";
import { FormSkeleton } from "@/components/forms/FormFeedback";
import { QuoteFormFromParams } from "@/components/forms/QuoteForm";
import { PageHero } from "@/components/layout/PageHero";
import { Container } from "@/components/ui/Container";

export const metadata = pageMetadata({
  title: "Request a Quote",
  description:
    "Request a quote for general or specialized pharmaceutical formulations. Share your products, quantities and destination country.",
  path: routes.requestQuote,
});

const tips = [
  "Product names with strengths and dosage forms",
  "Quantities, including units and pack sizes",
  "Destination country and any registration status",
  "Documents you need with the shipment",
  "Preferred delivery timeline",
];

export default function RequestQuotePage() {
  return (
    <>
      <PageHero
        eyebrow="Request a Quote"
        title="Tell us what you need to source"
        description="Share your product requirements and destination. Our team reviews every request and responds with sourcing options, documentation details and commercial terms."
        breadcrumbs={[{ label: "Home", href: routes.home }, { label: "Request a Quote" }]}
      />

      <section aria-label="Quote request" className="bg-white py-14 sm:py-20">
        <Container className="grid gap-8 lg:grid-cols-12 lg:gap-12">
          <div className="lg:col-span-8">
            <Suspense fallback={<FormSkeleton />}>
              <QuoteFormFromParams />
            </Suspense>
          </div>

          <aside className="space-y-6 lg:col-span-4" aria-label="Quote request guidance">
            <div className="rounded-3xl border border-line bg-surface p-6">
              <h2 className="flex items-center gap-2 font-bold text-brand-900">
                <ListChecks className="h-5 w-5 text-accent-600" aria-hidden="true" />
                For a faster, more accurate quote
              </h2>
              <ul className="mt-4 list-disc space-y-2 pl-5 text-sm leading-relaxed text-muted marker:text-accent-500">
                {tips.map((tip) => (
                  <li key={tip}>{tip}</li>
                ))}
              </ul>
            </div>

            <div className="rounded-3xl bg-brand-900 p-6 text-white">
              <Lock className="h-6 w-6 text-accent-300" aria-hidden="true" />
              <h2 className="mt-3 font-bold">Your information stays private</h2>
              <p className="mt-2 text-sm leading-relaxed text-white/75">
                Enquiry details are used only to respond to your request. Pricing and availability are shared directly
                with you, never published.
              </p>
            </div>

            <div className="rounded-3xl border border-line bg-white p-6 shadow-[var(--shadow-card)]">
              <h2 className="font-bold text-brand-900">Not sure what to request yet?</h2>
              <p className="mt-2 text-sm leading-relaxed text-muted">Browse the catalogue or send us a general question.</p>
              <div className="mt-4 flex flex-col gap-2">
                <Link href={routes.products} className="inline-flex items-center gap-1.5 text-sm font-semibold text-accent-600 hover:text-accent-700">
                  Browse products
                  <ArrowRight className="h-4 w-4" aria-hidden="true" />
                </Link>
                <Link href={routes.contact} className="inline-flex items-center gap-1.5 text-sm font-semibold text-accent-600 hover:text-accent-700">
                  Contact our team
                  <ArrowRight className="h-4 w-4" aria-hidden="true" />
                </Link>
              </div>
            </div>
          </aside>
        </Container>
      </section>
    </>
  );
}
