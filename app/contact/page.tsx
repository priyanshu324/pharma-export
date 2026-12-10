import Link from "next/link";
import { Suspense } from "react";
import { ArrowRight, CalendarCheck, Clock, Mail, MapPin, Phone, type LucideIcon } from "lucide-react";

import { pageMetadata } from "@/lib/seo";
import { contact, routes, type ContactItem } from "@/lib/site";
import { ContactFormFromParams } from "@/components/forms/ContactForm";
import { FormSkeleton } from "@/components/forms/FormFeedback";
import { PageHero } from "@/components/layout/PageHero";
import { Container } from "@/components/ui/Container";

export const metadata = pageMetadata({
  title: "Contact Us",
  description:
    "Contact our pharmaceutical export team with a general question or a business enquiry about sourcing, documentation or partnerships.",
  path: routes.contact,
});

const contactIcons: Record<ContactItem["kind"], LucideIcon> = {
  email: Mail,
  phone: Phone,
  address: MapPin,
};

export default function ContactPage() {
  return (
    <>
      <PageHero
        eyebrow="Contact Us"
        title="Let's discuss your pharmaceutical sourcing needs"
        description="Send a general question or a business enquiry. For product pricing and availability, a quote request gives our team everything needed to respond."
        breadcrumbs={[{ label: "Home", href: routes.home }, { label: "Contact Us" }]}
      />

      <section aria-label="Contact options" className="bg-white py-14 sm:py-20">
        <Container className="grid gap-8 lg:grid-cols-12 lg:gap-12">
          <div id="enquiry-form" className="lg:col-span-7">
            <Suspense fallback={<FormSkeleton />}>
              <ContactFormFromParams />
            </Suspense>
          </div>

          <aside className="space-y-6 lg:col-span-5" aria-label="Company contact details">
            <div className="rounded-3xl border border-line bg-surface p-6 sm:p-8">
              <h2 className="text-lg font-bold text-brand-900">Company contact details</h2>
              <p className="mt-1 text-sm text-muted">Our direct contact details will be published here once confirmed.</p>
              <ul className="mt-6 space-y-5">
                {contact.map((item) => {
                  const Icon = contactIcons[item.kind];
                  return (
                    <li key={item.label} className="flex gap-4">
                      <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-white text-brand-800 shadow-sm">
                        <Icon className="h-5 w-5" aria-hidden="true" />
                      </span>
                      <span>
                        <span className="block text-sm font-semibold text-brand-900">{item.label}</span>
                        <span className="block text-sm text-muted">{item.value ?? "To be announced"}</span>
                      </span>
                    </li>
                  );
                })}
                <li className="flex gap-4">
                  <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-white text-brand-800 shadow-sm">
                    <Clock className="h-5 w-5" aria-hidden="true" />
                  </span>
                  <span>
                    <span className="block text-sm font-semibold text-brand-900">Business hours</span>
                    <span className="block text-sm text-muted">To be announced (India Standard Time)</span>
                  </span>
                </li>
              </ul>
            </div>

            <div className="rounded-3xl bg-brand-900 p-6 text-white sm:p-8">
              <CalendarCheck className="h-7 w-7 text-accent-300" aria-hidden="true" />
              <h2 className="mt-4 text-xl font-bold">Request a consultation</h2>
              <p className="mt-2 text-sm leading-relaxed text-white/75">
                Planning a new sourcing programme or entering a new market? Ask for a consultation and tell us what you
                would like to discuss.
              </p>
              <Link
                href={`${routes.contact}?type=consultation#enquiry-form`}
                className="mt-6 inline-flex h-11 items-center gap-2 rounded-xl bg-accent-600 px-5 font-semibold text-white transition-colors hover:bg-accent-700"
              >
                Request a consultation
                <ArrowRight className="h-4 w-4" aria-hidden="true" />
              </Link>
            </div>

            <div className="rounded-3xl border border-line bg-white p-6 shadow-[var(--shadow-card)] sm:p-8">
              <h2 className="text-lg font-bold text-brand-900">Need pricing for specific products?</h2>
              <p className="mt-2 text-sm leading-relaxed text-muted">
                Use the quote request form to share products, quantities and destination in one place.
              </p>
              <Link
                href={routes.requestQuote}
                className="mt-4 inline-flex items-center gap-1.5 font-semibold text-accent-600 transition-colors hover:text-accent-700"
              >
                Go to Request a Quote
                <ArrowRight className="h-4 w-4" aria-hidden="true" />
              </Link>
            </div>
          </aside>
        </Container>
      </section>
    </>
  );
}
