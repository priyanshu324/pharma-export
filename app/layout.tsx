import type { Metadata, Viewport } from "next";
import { Inter } from "next/font/google";
import "./globals.css";

import { brand, siteUrl } from "@/lib/site";
import { Footer } from "@/components/layout/Footer";
import { Navbar } from "@/components/layout/Navbar";
import { BackToTop } from "@/components/ui/BackToTop";
import { MotionProvider } from "@/components/ui/MotionProvider";

const inter = Inter({
  variable: "--font-inter",
  subsets: ["latin"],
  display: "swap",
});

const defaultTitle = `${brand.name} | Reliable Pharmaceutical Exports from India`;
const defaultDescription =
  "India-based pharmaceutical merchant exporter supplying general and specialized pharmaceutical formulations, sourced from verified Indian manufacturers, to international B2B buyers in Nepal and Kenya.";

/**
 * Site-wide SEO defaults. Inner pages set their own title/description/Open
 * Graph via `pageMetadata()`; `app/opengraph-image.tsx` supplies the share image.
 */
export const metadata: Metadata = {
  metadataBase: new URL(siteUrl),
  title: { default: defaultTitle, template: `%s | ${brand.name}` },
  description: defaultDescription,
  applicationName: brand.name,
  alternates: { canonical: "/" },
  openGraph: {
    type: "website",
    siteName: brand.name,
    locale: "en_GB",
    url: "/",
    title: defaultTitle,
    description: defaultDescription,
  },
  twitter: { card: "summary_large_image", title: defaultTitle, description: defaultDescription },
};

export const viewport: Viewport = {
  themeColor: "#0B3D91",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    // suppressHydrationWarning: browser extensions (e.g. QuillBot adds
    // data-qb-installed, Grammarly adds data-gr-* attributes) modify <html> and
    // <body> before React hydrates. This only ignores attribute differences on
    // these two elements; mismatches anywhere in the page content still report.
    <html
      lang="en"
      data-scroll-behavior="smooth"
      className={`${inter.variable} antialiased`}
      suppressHydrationWarning
    >
      <body className="flex min-h-full flex-col" suppressHydrationWarning>
        <noscript>
          <style>{"[data-reveal]{opacity:1!important;transform:none!important}"}</style>
        </noscript>
        <a
          href="#main-content"
          className="sr-only focus:not-sr-only focus:fixed focus:left-4 focus:top-4 focus:z-[60] focus:rounded-lg focus:bg-white focus:px-4 focus:py-2 focus:text-sm focus:font-semibold focus:text-brand-800 focus:shadow-lg"
        >
          Skip to content
        </a>
        <MotionProvider>
        <Navbar />
        {/* tabIndex -1: programmatic focus target for the skip link and Back to Top. */}
        <main id="main-content" tabIndex={-1} className="flex-1 focus:outline-none">
          {children}
        </main>
        <Footer />
        <BackToTop />
        </MotionProvider>
      </body>
    </html>
  );
}
