import Link from "next/link";

import { brand, routes } from "@/lib/site";

type LogoProps = {
  /** "dark" for light backgrounds (header), "light" for the navy footer. */
  tone?: "dark" | "light";
  className?: string;
};

/**
 * Placeholder mark: a globe crossed by a capsule, signalling pharmaceutical
 * supply and global trade. Swap the mark or `brand.name` later without
 * touching the layouts that use it.
 */
export function LogoMark({ className = "h-9 w-9" }: { className?: string }) {
  return (
    <svg viewBox="0 0 40 40" className={className} aria-hidden="true" focusable="false">
      <rect width="40" height="40" rx="10" fill="#0B3D91" />
      <g fill="none" stroke="#FFFFFF" strokeOpacity="0.55" strokeWidth="1.5">
        <circle cx="20" cy="20" r="11" />
        <ellipse cx="20" cy="20" rx="4.8" ry="11" />
        <path d="M9 20h22" />
      </g>
      <g transform="rotate(-45 20 20)">
        <rect x="11.5" y="16.25" width="17" height="7.5" rx="3.75" fill="#FFFFFF" />
        <path d="M15.25 16.25H20v7.5h-4.75a3.75 3.75 0 0 1 0-7.5Z" fill="#14B8C4" />
      </g>
    </svg>
  );
}

export function Logo({ tone = "dark", className = "" }: LogoProps) {
  const nameColor = tone === "dark" ? "text-brand-800" : "text-white";
  const descriptorColor = tone === "dark" ? "text-muted" : "text-white/60";

  return (
    <Link
      href={routes.home}
      className={`inline-flex shrink-0 items-center gap-2.5 ${className}`}
    >
      <LogoMark />
      <span className="flex flex-col leading-none">
        <span className={`text-[1.0625rem] font-extrabold tracking-tight ${nameColor}`}>
          {brand.name}
        </span>
        <span
          className={`mt-1 text-[0.6875rem] font-semibold uppercase tracking-[0.18em] ${descriptorColor}`}
        >
          {brand.descriptor}
        </span>
      </span>
      {/* The accessible name starts with the visible text (WCAG 2.5.3, label in name). */}
      <span className="sr-only"> (home)</span>
    </Link>
  );
}
