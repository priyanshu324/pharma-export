"use client";

import { LazyMotion } from "framer-motion";
import type { ReactNode } from "react";

const loadFeatures = () => import("./motionFeatures").then((mod) => mod.default);

/**
 * Animation features load after the page is interactive, so the motion engine (~40 kB) stays out of the
 * critical bundle. Components use `m.*` instead of `motion.*`; `strict` catches any `motion.*` that slips in.
 */
export function MotionProvider({ children }: { children: ReactNode }) {
  return (
    <LazyMotion features={loadFeatures} strict>
      {children}
    </LazyMotion>
  );
}
