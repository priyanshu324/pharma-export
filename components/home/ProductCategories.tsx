import Image, { type StaticImageData } from "next/image";
import Link from "next/link";
import { ArrowRight, Pill, Syringe, type LucideIcon } from "lucide-react";

import generalImage from "@/public/images/category-general-capsules-blister.jpg";
import specializedImage from "@/public/images/category-specialized-injectable-vials.jpg";
import type { ProductCategory } from "@/lib/products";
import { routes } from "@/lib/site";
import { Container } from "@/components/ui/Container";
import { Reveal } from "@/components/ui/Reveal";
import { SectionHeading } from "@/components/ui/SectionHeading";

type Category = {
  key: ProductCategory;
  index: string;
  title: string;
  description: string;
  forms: string[];
  image: StaticImageData;
  alt: string;
  icon: LucideIcon;
};

/** Category previews only — no specific products, registrations or stock are implied. */
const categories: Category[] = [
  {
    key: "general",
    index: "01",
    title: "General Pharmaceuticals",
    description: "Essential pharmaceutical formulations across major therapeutic categories.",
    forms: ["Tablets", "Capsules", "Oral formulations"],
    image: generalImage,
    alt: "Capsules sealed in clear blister packaging on a teal surface",
    icon: Pill,
  },
  {
    key: "specialized",
    index: "02",
    title: "Specialized Pharmaceuticals",
    description:
      "Specialized formulations for specific healthcare and therapeutic requirements.",
    forms: ["Injectables", "Vials", "Specialized packaging"],
    image: specializedImage,
    alt: "Glass pharmaceutical vials with blue caps arranged on a white surface",
    icon: Syringe,
  },
];

export function ProductCategories() {
  return (
    <section id="products" aria-labelledby="products-title" className="bg-white py-20 sm:py-24 lg:py-28">
      <Container>
        <Reveal>
          <SectionHeading
            id="products-title"
            eyebrow="Our Products"
            title="Our Pharmaceutical Portfolio"
            description="Two focused categories covering essential and specialized formulations. Product availability and documentation are confirmed for each enquiry."
          />
        </Reveal>

        <div className="mt-14 grid gap-6 md:grid-cols-2 lg:gap-8">
          {categories.map((category, i) => {
            const Icon = category.icon;
            return (
              <Reveal key={category.title} delay={i * 0.1} className="h-full">
                <article className="group flex h-full flex-col overflow-hidden rounded-3xl border border-line bg-white shadow-[var(--shadow-card)] transition-[box-shadow,border-color] duration-300 hover:border-accent-300 hover:shadow-[var(--shadow-card-hover)]">
                  <div className="relative aspect-[16/10] overflow-hidden">
                    <Image
                      src={category.image}
                      alt={category.alt}
                      fill
                      placeholder="blur"
                      sizes="(min-width: 1280px) 600px, (min-width: 768px) 50vw, 100vw"
                      className="object-cover transition-transform duration-700 ease-out group-hover:scale-[1.04] motion-reduce:transition-none motion-reduce:group-hover:scale-100"
                    />
                    <div className="absolute inset-0 bg-gradient-to-t from-brand-950/45 via-transparent to-transparent" aria-hidden="true" />
                    <span className="absolute left-5 top-5 inline-flex items-center gap-2 rounded-full bg-white/95 px-3 py-1.5 text-xs font-semibold text-brand-900 shadow-sm">
                      <Icon className="h-3.5 w-3.5 text-accent-600" aria-hidden="true" />
                      Category {category.index}
                    </span>
                  </div>

                  <div className="flex flex-1 flex-col p-6 sm:p-8">
                    <h3 className="text-2xl font-bold tracking-tight text-brand-900">{category.title}</h3>
                    <p className="mt-3 text-pretty leading-relaxed text-muted">{category.description}</p>

                    <ul className="mt-5 flex flex-wrap gap-2" aria-label={`${category.title} dosage forms`}>
                      {category.forms.map((form) => (
                        <li
                          key={form}
                          className="rounded-full border border-brand-800/10 bg-mist px-3 py-1 text-xs font-medium text-brand-800"
                        >
                          {form}
                        </li>
                      ))}
                    </ul>

                    <div className="mt-auto pt-7">
                      <Link
                        href={`${routes.products}?category=${category.key}`}
                        className="inline-flex items-center gap-3 font-semibold text-accent-600 transition-colors hover:text-accent-700"
                      >
                        Explore {category.title}
                        <span className="flex h-9 w-9 items-center justify-center rounded-full bg-accent-600 text-white transition-[transform,background-color] duration-300 group-hover:translate-x-1 group-hover:bg-accent-700">
                          <ArrowRight className="h-4 w-4" aria-hidden="true" />
                        </span>
                      </Link>
                    </div>
                  </div>
                </article>
              </Reveal>
            );
          })}
        </div>
      </Container>
    </section>
  );
}
