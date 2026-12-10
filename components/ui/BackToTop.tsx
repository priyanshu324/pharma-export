"use client";

import { AnimatePresence, m, useReducedMotion } from "framer-motion";
import { ArrowUp } from "lucide-react";
import { useEffect, useState } from "react";

type BackToTopProps = {
  /** Distance scrolled (px) before the button appears. */
  threshold?: number;
  /**
   * Element that receives focus after returning to the top, so keyboard users
   * continue from the start of the page instead of from the footer.
   */
  focusTargetId?: string;
};

/**
 * Floating bottom-left button that returns the visitor to the top of the page.
 * Rendered only past `threshold`, so it never sits in the tab order while hidden.
 */
export function BackToTop({ threshold = 400, focusTargetId = "main-content" }: BackToTopProps) {
  const [visible, setVisible] = useState(false);
  const reduceMotion = useReducedMotion();

  useEffect(() => {
    // Setting the same boolean bails out in React, so this only re-renders
    // when the threshold is actually crossed.
    const onScroll = () => setVisible(window.scrollY > threshold);
    onScroll();
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, [threshold]);

  const scrollToTop = () => {
    const prefersReduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    window.scrollTo({ top: 0, behavior: prefersReduced ? "auto" : "smooth" });
    // The button unmounts once the page is back near the top; hand focus to the
    // start of the content first so it is never lost to <body>.
    document.getElementById(focusTargetId)?.focus({ preventScroll: true });
  };

  return (
    <AnimatePresence>
      {visible ? (
        <m.button
          key="back-to-top"
          type="button"
          onClick={scrollToTop}
          aria-label="Back to top"
          title="Back to top"
          initial={reduceMotion ? { opacity: 0 } : { opacity: 0, y: 12, scale: 0.9 }}
          animate={{ opacity: 1, y: 0, scale: 1 }}
          exit={reduceMotion ? { opacity: 0 } : { opacity: 0, y: 12, scale: 0.9 }}
          transition={{ duration: 0.2, ease: "easeOut" }}
          className="group fixed bottom-[max(1rem,env(safe-area-inset-bottom))] left-[max(1rem,env(safe-area-inset-left))] z-40 flex h-12 w-12 items-center justify-center rounded-full bg-brand-800 text-white shadow-[var(--shadow-float)] ring-1 ring-white/20 transition-colors duration-200 hover:bg-accent-600 focus-visible:bg-accent-600 sm:bottom-[max(1.5rem,env(safe-area-inset-bottom))] sm:left-[max(1.5rem,env(safe-area-inset-left))]"
        >
          <ArrowUp
            className="h-5 w-5 transition-transform duration-200 ease-out group-hover:-translate-y-0.5 motion-reduce:transition-none motion-reduce:group-hover:translate-y-0"
            strokeWidth={2.25}
            aria-hidden="true"
          />
        </m.button>
      ) : null}
    </AnimatePresence>
  );
}
