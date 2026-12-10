"use client";

import { m, useReducedMotion } from "framer-motion";
import type { ReactNode } from "react";

type RevealProps = {
  children: ReactNode;
  /** Seconds to wait before animating; used to stagger siblings. */
  delay?: number;
  /** Animate on mount instead of when scrolled into view (hero). */
  onMount?: boolean;
  /** Vertical travel in px. */
  y?: number;
  className?: string;
};

/**
 * Subtle fade-and-rise used for section reveals. Users who prefer reduced
 * motion get the content immediately with no transform.
 *
 * Above-the-fold content (onMount) only rises: it is fully opaque from the first paint, so the
 * largest contentful paint never waits for JavaScript. Without JavaScript, a <noscript> rule in the
 * root layout shows every reveal.
 */
export function Reveal({
  children,
  delay = 0,
  onMount = false,
  y = 18,
  className,
}: RevealProps) {
  const reduce = useReducedMotion();

  if (reduce) {
    return <div className={className}>{children}</div>;
  }

  const target = { opacity: 1, y: 0 };
  const transition = { duration: 0.6, delay, ease: [0.22, 1, 0.36, 1] as const };

  return (
    <m.div
      data-reveal=""
      className={className}
      initial={onMount ? { y } : { opacity: 0, y }}
      {...(onMount
        ? { animate: target }
        : { whileInView: target, viewport: { once: true, margin: "0px 0px -12% 0px" } })}
      transition={transition}
    >
      {children}
    </m.div>
  );
}
