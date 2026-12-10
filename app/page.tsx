import { AboutSection } from "@/components/home/AboutSection";
import { CTASection } from "@/components/home/CTASection";
import { Hero } from "@/components/home/Hero";
import { MarketsSection } from "@/components/home/MarketsSection";
import { ProductCategories } from "@/components/home/ProductCategories";
import { TrustFeatures } from "@/components/home/TrustFeatures";

export default function HomePage() {
  return (
    <>
      <Hero />
      <AboutSection />
      <TrustFeatures />
      <ProductCategories />
      <MarketsSection />
      <CTASection />
    </>
  );
}
