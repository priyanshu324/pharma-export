import type { NextConfig } from "next";

const production = process.env.NODE_ENV === "production";

/**
 * Response headers for every page. Next.js streams inline bootstrap scripts, so script-src needs
 * 'unsafe-inline' without per-request nonces; everything else is limited to this origin. The site loads
 * no third-party scripts, fonts (next/font self-hosts them) or images.
 */
const contentSecurityPolicy = [
  "default-src 'self'",
  `script-src 'self' 'unsafe-inline'${production ? "" : " 'unsafe-eval'"}`,
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data: blob:",
  "font-src 'self'",
  `connect-src 'self'${production ? "" : " ws: wss:"}`,
  "object-src 'none'",
  "base-uri 'self'",
  "form-action 'self'",
  "frame-ancestors 'none'",
  ...(production ? ["upgrade-insecure-requests"] : []),
].join("; ");

const securityHeaders = [
  { key: "Content-Security-Policy", value: contentSecurityPolicy },
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "X-Frame-Options", value: "DENY" },
  { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
  { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=(), payment=(), usb=(), interest-cohort=()" },
  { key: "Cross-Origin-Opener-Policy", value: "same-origin" },
  // HSTS only over HTTPS in production; preload is left for the domain owner to opt into.
  ...(production ? [{ key: "Strict-Transport-Security", value: "max-age=63072000; includeSubDomains" }] : []),
];

const nextConfig: NextConfig = {
  /* config options here */
  cacheComponents: true,
  poweredByHeader: false,
  // Self-contained server bundle for the production container (see Dockerfile).
  output: "standalone",
  images: { formats: ["image/avif", "image/webp"], minimumCacheTTL: 60 * 60 * 24 * 30 },
  async headers() {
    return [
      { source: "/:path*", headers: securityHeaders },
      // On Vercel, never cache proxied API responses at the CDN: they are private to the signed-in user.
      // (The API also sends Cache-Control: no-store on every response.) VERCEL is set only by Vercel builds.
      ...(process.env.VERCEL
        ? [{ source: "/api/:path*", headers: [{ key: "x-vercel-enable-rewrite-caching", value: "0" }] }]
        : []),
    ];
  },
  partialPrefetching: true,
  reactCompiler: true,
  // Dev-only badge defaults to bottom-left, where the Back to Top button lives.
  devIndicators: { position: "bottom-right" },
  /**
   * The browser only ever talks to this origin. `/api/*` is forwarded to the
   * FastAPI backend, so session cookies are first-party and no backend URL or
   * secret reaches client code. BACKEND_URL is server-side configuration.
   */
  async rewrites() {
    const backend = process.env.BACKEND_URL ?? "http://127.0.0.1:8000";
    return [{ source: "/api/:path*", destination: `${backend}/api/:path*` }];
  },
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
