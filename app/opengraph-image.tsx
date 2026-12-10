import { ImageResponse } from "next/og";

import { brand } from "@/lib/site";

/** Branded share image used by every route (overridable per segment later). */
export const alt = `${brand.name} — Reliable Pharmaceutical Exports from India`;
export const size = { width: 1200, height: 630 };
export const contentType = "image/png";

export default function OpengraphImage() {
  return new ImageResponse(
    (
      <div
        style={{
          width: "100%",
          height: "100%",
          display: "flex",
          flexDirection: "column",
          justifyContent: "space-between",
          padding: 72,
          background: "linear-gradient(135deg, #061f4d 0%, #0b3d91 58%, #0b7f8a 100%)",
          color: "#ffffff",
          fontFamily: "sans-serif",
        }}
      >
        <div style={{ display: "flex", alignItems: "center", gap: 22 }}>
          <svg width="76" height="76" viewBox="0 0 40 40">
            <rect width="40" height="40" rx="10" fill="#ffffff" fillOpacity="0.14" />
            <g fill="none" stroke="#FFFFFF" strokeOpacity="0.6" strokeWidth="1.5">
              <circle cx="20" cy="20" r="11" />
              <ellipse cx="20" cy="20" rx="4.8" ry="11" />
              <path d="M9 20h22" />
            </g>
            <g transform="rotate(-45 20 20)">
              <rect x="11.5" y="16.25" width="17" height="7.5" rx="3.75" fill="#FFFFFF" />
              <path d="M15.25 16.25H20v7.5h-4.75a3.75 3.75 0 0 1 0-7.5Z" fill="#14B8C4" />
            </g>
          </svg>
          <div style={{ display: "flex", flexDirection: "column" }}>
            <div style={{ fontSize: 40, fontWeight: 800, letterSpacing: -1 }}>{brand.name}</div>
            <div style={{ fontSize: 18, letterSpacing: 6, opacity: 0.7 }}>{brand.descriptor.toUpperCase()}</div>
          </div>
        </div>

        <div style={{ display: "flex", flexDirection: "column" }}>
          <div style={{ fontSize: 68, fontWeight: 800, lineHeight: 1.08, letterSpacing: -2, maxWidth: 960 }}>
            Reliable Pharmaceutical Exports for a Healthier World
          </div>
          <div style={{ fontSize: 28, marginTop: 28, opacity: 0.82, maxWidth: 900 }}>{brand.tagline}</div>
        </div>
      </div>
    ),
    size,
  );
}
