import type { MetadataRoute } from "next";

import { siteUrl } from "@/lib/site";

export default function robots(): MetadataRoute.Robots {
  return {
    rules: {
      userAgent: "*",
      allow: "/",
      // Signed-in areas and one-time-link pages carry no public content.
      disallow: ["/api/", "/account", "/portal", "/admin", "/login", "/verify-email", "/forgot-password", "/reset-password"],
    },
    sitemap: new URL("/sitemap.xml", siteUrl).toString(),
  };
}
