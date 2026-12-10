import { Suspense } from "react";

import productsHero from "@/public/images/products-assorted-tablets-capsules.jpg";
import { DEMO_DATA_NOTICE } from "@/lib/products";
import { pageMetadata } from "@/lib/seo";
import { routes } from "@/lib/site";
import { PageHero } from "@/components/layout/PageHero";
import { ProductExplorer, ProductExplorerSkeleton } from "@/components/products/ProductExplorer";
import { CTABand } from "@/components/shared/CTABand";
import { Container } from "@/components/ui/Container";
import { Notice } from "@/components/ui/Notice";

export const metadata = pageMetadata({
  title: "Products",
  description:
    "Browse our pharmaceutical portfolio of general and specialized formulations. Search and filter by dosage form and therapeutic category.",
  path: routes.products,
});

export default function ProductsPage() {
  return (
    <>
      <PageHero
        eyebrow="Our Products"
        title="Our Pharmaceutical Portfolio"
        description="General and specialized pharmaceutical formulations sourced from verified Indian manufacturers. Search the catalogue or filter by category, dosage form and therapeutic area."
        breadcrumbs={[{ label: "Home", href: routes.home }, { label: "Products" }]}
        image={productsHero}
        imageAlt="Assorted pharmaceutical tablets and capsules in different colours"
      />

      <section aria-label="Product catalogue" className="bg-white py-12 sm:py-16">
        <Container>
          <Notice tone="demo" title="Demonstration catalogue" className="mb-10">
            {DEMO_DATA_NOTICE} Pricing, batch availability and manufacturer details are shared privately with verified
            buyers on request.
          </Notice>
          <Suspense fallback={<ProductExplorerSkeleton />}>
            <ProductExplorer />
          </Suspense>
        </Container>
      </section>

      <CTABand
        title="Can't find the product you need?"
        description="Send us your product list. We can review sourcing for formulations beyond this demonstration catalogue."
      />
    </>
  );
}
