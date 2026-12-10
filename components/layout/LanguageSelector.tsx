"use client";

import { AnimatePresence, m } from "framer-motion";
import { Check, ChevronDown, Languages } from "lucide-react";
import { useEffect, useId, useRef, useState } from "react";

/**
 * Language selector — visual placeholder for Phase 1. English is the only
 * available language; the menu states that more are planned so the control
 * is honest rather than decorative.
 */
export function LanguageSelector() {
  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);
  const buttonRef = useRef<HTMLButtonElement>(null);
  const menuId = useId();

  useEffect(() => {
    if (!open) return;
    const onPointerDown = (event: PointerEvent) => {
      if (!rootRef.current?.contains(event.target as Node)) setOpen(false);
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setOpen(false);
        buttonRef.current?.focus();
      }
    };
    document.addEventListener("pointerdown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("pointerdown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [open]);

  return (
    <div ref={rootRef} className="relative">
      <button
        ref={buttonRef}
        type="button"
        aria-expanded={open}
        aria-controls={menuId}
        aria-label="EN: select language (current: English)"
        onClick={() => setOpen((value) => !value)}
        className="inline-flex h-10 items-center gap-1 whitespace-nowrap rounded-lg px-2 text-sm font-medium text-ink transition-colors hover:bg-mist hover:text-brand-800"
      >
        <Languages className="h-4 w-4 text-brand-800" aria-hidden="true" />
        EN
        <ChevronDown
          className={`hidden h-3.5 w-3.5 text-muted transition-transform duration-200 xl:block ${open ? "rotate-180" : ""}`}
          aria-hidden="true"
        />
      </button>

      <AnimatePresence>
        {open ? (
          <m.div
            id={menuId}
            initial={{ opacity: 0, y: -6 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -6 }}
            transition={{ duration: 0.16, ease: "easeOut" }}
            className="absolute right-0 top-full z-50 mt-2 w-60 rounded-xl border border-line bg-white p-1.5 shadow-[var(--shadow-float)]"
          >
            <p className="px-3 pb-1.5 pt-2 text-[0.6875rem] font-semibold uppercase tracking-[0.14em] text-muted">
              Language
            </p>
            <button
              type="button"
              aria-current="true"
              onClick={() => setOpen(false)}
              className="flex w-full items-center justify-between rounded-lg bg-mist px-3 py-2 text-left text-sm font-medium text-brand-900"
            >
              English
              <Check className="h-4 w-4 text-accent-600" aria-hidden="true" />
            </button>
            <p className="px-3 pb-1.5 pt-2.5 text-xs leading-relaxed text-muted">
              Additional languages are planned for a future release.
            </p>
          </m.div>
        ) : null}
      </AnimatePresence>
    </div>
  );
}
