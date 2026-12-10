import Link from "next/link";
import type { ComponentPropsWithoutRef, ReactNode } from "react";

type Variant = "primary" | "secondary" | "light" | "outline-light";
type Size = "md" | "lg";

const base =
  "group inline-flex items-center justify-center gap-2 whitespace-nowrap rounded-xl font-semibold transition-[background-color,border-color,color,box-shadow,transform] duration-200 ease-out active:translate-y-px";

const variants: Record<Variant, string> = {
  primary:
    "bg-accent-600 text-white shadow-[0_6px_16px_-6px_rgb(11_127_138/0.55)] hover:bg-accent-700 hover:shadow-[0_10px_22px_-8px_rgb(11_127_138/0.6)]",
  secondary:
    "border border-brand-800/25 bg-white text-brand-800 hover:border-brand-800 hover:bg-brand-50",
  light: "bg-white text-brand-900 hover:bg-mist",
  "outline-light":
    "border border-white/40 text-white hover:border-white hover:bg-white/10",
};

const sizes: Record<Size, string> = {
  md: "h-11 px-5 text-[0.9375rem]",
  lg: "h-12 px-6 text-base",
};

type ButtonLinkProps = {
  href: string;
  variant?: Variant;
  size?: Size;
  /** Optional trailing icon, nudged on hover. */
  icon?: ReactNode;
  children: ReactNode;
} & Omit<ComponentPropsWithoutRef<"a">, "href" | "children">;

/**
 * Link styled as a button. CTAs navigate (to pages or in-page sections), so
 * this renders a Next.js <Link> (an anchor) rather than a <button>.
 */
export function ButtonLink({
  href,
  variant = "primary",
  size = "md",
  icon,
  children,
  className = "",
  ...props
}: ButtonLinkProps) {
  return (
    <Link
      href={href}
      className={`${base} ${variants[variant]} ${sizes[size]} ${className}`}
      {...props}
    >
      {children}
      {icon ? (
        <span
          aria-hidden="true"
          className="transition-transform duration-200 group-hover:translate-x-0.5"
        >
          {icon}
        </span>
      ) : null}
    </Link>
  );
}
