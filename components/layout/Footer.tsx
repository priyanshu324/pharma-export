import Link from "next/link";
import { ArrowRight, Mail, MapPin, Phone, type LucideIcon } from "lucide-react";

import {
  brand,
  contact,
  copyrightYear,
  mainNav,
  marketLinks,
  productCategoryLinks,
  routes,
  type ContactItem,
} from "@/lib/site";
import { Container } from "@/components/ui/Container";
import { Logo } from "./Logo";

const contactIcons: Record<ContactItem["kind"], LucideIcon> = {
  email: Mail,
  phone: Phone,
  address: MapPin,
};

const linkClass =
  "text-sm text-white/70 transition-colors duration-200 hover:text-white";

function FooterColumn({ title, links }: { title: string; links: readonly { label: string; href: string }[] }) {
  return (
    <div>
      <h2 className="text-sm font-semibold text-white">{title}</h2>
      <ul className="mt-4 space-y-3">
        {links.map((link) => (
          <li key={link.label}>
            <Link href={link.href} className={linkClass}>
              {link.label}
            </Link>
          </li>
        ))}
      </ul>
    </div>
  );
}

export function Footer() {
  const quickLinks = [
    ...mainNav,
    { label: "Request a Quote", href: routes.requestQuote },
    { label: "Buyer Login", href: "/login" },
    { label: "Register as a Buyer", href: "/register" },
  ];

  return (
    <footer aria-labelledby="footer-title" className="bg-brand-950 text-white">
      <h2 id="footer-title" className="sr-only">
        Site footer and contact information
      </h2>
      {/* Bottom padding keeps the last footer row clear of the floating Back to Top button. */}
      <Container className="pb-24 pt-16 sm:pt-20">
        <div className="grid gap-12 sm:grid-cols-2 lg:grid-cols-[1.5fr_0.9fr_1.2fr_0.7fr_1.4fr] lg:gap-10">
          <div className="sm:col-span-2 lg:col-span-1">
            <Logo tone="light" />
            <p className="mt-5 max-w-sm text-sm leading-relaxed text-white/70">{brand.shortDescription}</p>
            <p className="mt-4 max-w-sm text-sm font-medium text-accent-300">{brand.tagline}</p>
          </div>

          <FooterColumn title="Quick Links" links={quickLinks} />
          <FooterColumn title="Product Portfolio" links={productCategoryLinks} />
          <FooterColumn title="Markets" links={marketLinks} />

          <div>
            <h2 className="text-sm font-semibold text-white">Contact</h2>
            <ul className="mt-4 space-y-4">
              {contact.map((item) => {
                const Icon = contactIcons[item.kind];
                return (
                  <li key={item.label} className="flex gap-3">
                    <Icon className="mt-0.5 h-4 w-4 shrink-0 text-accent-300" aria-hidden="true" />
                    <span className="text-sm leading-snug">
                      <span className="block text-white/90">{item.label}</span>
                      <span className="block text-white/50">{item.value ?? "To be announced"}</span>
                    </span>
                  </li>
                );
              })}
            </ul>
            <Link
              href={routes.contact}
              className="mt-5 inline-flex items-center gap-1.5 text-sm font-semibold text-accent-300 transition-colors hover:text-white"
            >
              Contact form
              <ArrowRight className="h-4 w-4" aria-hidden="true" />
            </Link>
          </div>
        </div>

        <div className="mt-14 flex flex-col gap-4 border-t border-white/10 pt-6 text-sm text-white/55 sm:flex-row sm:items-center sm:justify-between">
          <p>
            © {copyrightYear} {brand.name}. All rights reserved.
          </p>
          <ul className="flex flex-wrap items-center gap-x-6 gap-y-2" aria-label="Legal">
            {["Privacy Policy", "Terms & Conditions"].map((label) => (
              <li key={label} className="inline-flex items-center gap-2">
                {label}
                <span className="rounded-full border border-white/20 px-2 py-0.5 text-[0.6875rem] font-semibold uppercase tracking-wider text-white/70">
                  Coming soon
                </span>
              </li>
            ))}
          </ul>
        </div>
      </Container>
    </footer>
  );
}
