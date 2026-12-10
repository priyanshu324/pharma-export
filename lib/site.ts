/**
 * Central site configuration.
 *
 * The company name is not final. Change `brand` here and every logo, heading,
 * footer and metadata reference updates without touching the layout.
 * Contact values are intentionally left as placeholders — do not fill them
 * with invented details.
 */

export const brand = {
  name: "YOUR BRAND",
  descriptor: "Pharma Exports",
  tagline: "Connecting Global Healthcare Through Trusted Pharmaceutical Supply.",
  shortDescription:
    "An India-based pharmaceutical merchant exporter supplying general and specialized formulations, sourced from verified Indian manufacturers, to international B2B buyers.",
} as const;

/**
 * Canonical site origin used for metadata, sitemap and Open Graph URLs.
 * Set NEXT_PUBLIC_SITE_URL once the production domain is known.
 */
export const siteUrl = process.env.NEXT_PUBLIC_SITE_URL ?? "http://localhost:3000";

/** Public routes. Every internal link should come from here. */
export const routes = {
  home: "/",
  about: "/about",
  quality: "/quality-compliance",
  products: "/products",
  markets: "/markets",
  contact: "/contact",
  requestQuote: "/request-quote",
} as const;

export type NavItem = { label: string; href: string };

export const mainNav: NavItem[] = [
  { label: "Home", href: routes.home },
  { label: "About Us", href: routes.about },
  { label: "Quality & Compliance", href: routes.quality },
  { label: "Products", href: routes.products },
  { label: "Markets", href: routes.markets },
  { label: "Contact Us", href: routes.contact },
];

/** True when `href` is the current page or one of its child pages. */
export function isActivePath(pathname: string, href: string): boolean {
  if (href === routes.home) return pathname === routes.home;
  return pathname === href || pathname.startsWith(`${href}/`);
}

export const productCategoryLinks = [
  { label: "General Pharmaceuticals", href: `${routes.products}?category=general` },
  { label: "Specialized Pharmaceuticals", href: `${routes.products}?category=specialized` },
] as const;

export const marketLinks = [
  { label: "Nepal", href: `${routes.markets}/nepal` },
  { label: "Kenya", href: `${routes.markets}/kenya` },
] as const;

export type ContactItem = {
  label: string;
  /** `null` renders a clearly marked "to be announced" placeholder. */
  value: string | null;
  kind: "email" | "phone" | "address";
};

/** Contact placeholders. Replace `value` only with confirmed details. */
export const contact: ContactItem[] = [
  { label: "Business email", value: null, kind: "email" },
  { label: "Phone / WhatsApp", value: null, kind: "phone" },
  { label: "Registered office (India)", value: null, kind: "address" },
];

export const copyrightYear = 2026;
