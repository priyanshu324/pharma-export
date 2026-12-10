import type { MetadataRoute } from "next";

import { markets } from "@/lib/markets";
import { products } from "@/lib/products";
import { routes, siteUrl } from "@/lib/site";

export default function sitemap(): MetadataRoute.Sitemap {
  const pages: { path: string; priority: number }[] = [
    { path: routes.home, priority: 1 },
    { path: routes.about, priority: 0.8 },
    { path: routes.quality, priority: 0.8 },
    { path: routes.products, priority: 0.9 },
    { path: routes.markets, priority: 0.8 },
    { path: routes.contact, priority: 0.7 },
    { path: routes.requestQuote, priority: 0.9 },
    { path: "/register", priority: 0.6 },
    ...markets.map((m) => ({ path: `${routes.markets}/${m.slug}`, priority: 0.7 })),
    ...products.map((p) => ({ path: `${routes.products}/${p.slug}`, priority: 0.6 })),
  ];

  return pages.map(({ path, priority }) => ({
    url: new URL(path, siteUrl).toString(),
    changeFrequency: "monthly",
    priority,
  }));
}
