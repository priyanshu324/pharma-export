"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { AnimatePresence, m, useReducedMotion } from "framer-motion";
import { ArrowRight, Menu, UserRound, X } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";

import { authRoutes } from "@/lib/auth/options";
import { isActivePath, mainNav, routes } from "@/lib/site";
import { ButtonLink } from "@/components/ui/Button";
import { Container } from "@/components/ui/Container";
import { LanguageSelector } from "./LanguageSelector";
import { Logo } from "./Logo";

export function Navbar() {
  const pathname = usePathname();
  const [menuOpen, setMenuOpen] = useState(false);
  const [scrolled, setScrolled] = useState(false);
  const toggleRef = useRef<HTMLButtonElement>(null);
  const firstMobileLinkRef = useRef<HTMLAnchorElement>(null);
  const reduceMotion = useReducedMotion();
  /** Body overflow value saved while the mobile menu locks page scrolling. */
  const savedOverflowRef = useRef<string | null>(null);

  const releaseScrollLock = useCallback(() => {
    if (savedOverflowRef.current === null) return;
    document.body.style.overflow = savedOverflowRef.current;
    savedOverflowRef.current = null;
  }, []);

  const closeMenu = useCallback(() => setMenuOpen(false), []);

  /**
   * Mobile links: release the scroll lock synchronously, before navigation,
   * so the destination never renders with page scrolling still locked.
   */
  const handleMobileNavigate = useCallback(() => {
    releaseScrollLock();
    setMenuOpen(false);
  }, [releaseScrollLock]);

  useEffect(() => {
    const onScroll = () => setScrolled(window.scrollY > 8);
    onScroll();
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, []);

  // Mobile menu: lock page scroll, close on Escape / desktop resize, move focus in.
  useEffect(() => {
    if (!menuOpen) return;
    savedOverflowRef.current = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    firstMobileLinkRef.current?.focus();

    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setMenuOpen(false);
        toggleRef.current?.focus();
      }
    };
    const desktop = window.matchMedia("(min-width: 1024px)");
    const onBreakpoint = (event: MediaQueryListEvent) => {
      if (event.matches) setMenuOpen(false);
    };

    document.addEventListener("keydown", onKeyDown);
    desktop.addEventListener("change", onBreakpoint);
    return () => {
      releaseScrollLock();
      document.removeEventListener("keydown", onKeyDown);
      desktop.removeEventListener("change", onBreakpoint);
    };
  }, [menuOpen, releaseScrollLock]);

  return (
    <header
      className={`sticky top-0 z-50 h-[var(--header-height)] border-b bg-white/95 backdrop-blur supports-[backdrop-filter]:bg-white/85 transition-shadow duration-300 ${
        scrolled ? "border-line shadow-[0_6px_24px_-18px_rgb(6_31_77/0.45)]" : "border-transparent"
      }`}
    >
      <Container className="flex h-full items-center justify-between gap-3 xl:gap-6">
        <Logo />

        <nav aria-label="Main" className="hidden lg:block">
          <ul className="flex items-center gap-0.5 xl:gap-1">
            {mainNav.map((item) => {
              const isActive = isActivePath(pathname, item.href);
              return (
                <li key={item.href}>
                  <Link
                    href={item.href}
                    aria-current={isActive ? "page" : undefined}
                    className={`relative inline-flex h-10 items-center whitespace-nowrap rounded-lg px-2 text-[0.8125rem] font-medium xl:text-sm transition-colors duration-200 hover:bg-mist hover:text-brand-800 xl:px-3.5 ${
                      isActive ? "text-brand-800" : "text-ink/80"
                    }`}
                  >
                    {item.label}
                    {isActive ? (
                      <m.span
                        layoutId="nav-active-indicator"
                        transition={
                          reduceMotion ? { duration: 0 } : { type: "spring", stiffness: 420, damping: 36 }
                        }
                        className="absolute inset-x-2 -bottom-[0.9rem] h-0.5 rounded-full bg-accent-500 xl:inset-x-3.5"
                        aria-hidden="true"
                      />
                    ) : null}
                  </Link>
                </li>
              );
            })}
          </ul>
        </nav>

        <div className="flex shrink-0 items-center gap-1.5 xl:gap-2">
          {/* 1024–1279px has no room for the language placeholder next to Buyer Login; it returns at xl. */}
          <div className="hidden xl:block">
            <LanguageSelector />
          </div>
          <Link
            href={authRoutes.login}
            aria-current={pathname === authRoutes.login ? "page" : undefined}
            title="Buyer Login"
            className="hidden h-10 items-center gap-1.5 whitespace-nowrap rounded-lg px-2.5 text-sm font-semibold text-brand-800 transition-colors hover:bg-mist lg:inline-flex xl:px-3"
          >
            <UserRound className="h-4 w-4" aria-hidden="true" />
            <span className="sr-only">Buyer Login</span>
          </Link>
          <div className="hidden sm:block">
            <ButtonLink
              href={routes.requestQuote}
              aria-current={pathname === routes.requestQuote ? "page" : undefined}
              className="h-10 px-3.5 text-sm xl:px-4"
              icon={<ArrowRight className="hidden h-4 w-4 xl:block" />}
            >
              Request a Quote
            </ButtonLink>
          </div>
          <button
            ref={toggleRef}
            type="button"
            onClick={() => setMenuOpen((open) => !open)}
            aria-expanded={menuOpen}
            aria-controls="mobile-menu"
            aria-label={menuOpen ? "Close menu" : "Open menu"}
            className="inline-flex h-10 w-10 items-center justify-center rounded-lg text-brand-900 transition-colors hover:bg-mist lg:hidden"
          >
            {menuOpen ? <X className="h-6 w-6" aria-hidden="true" /> : <Menu className="h-6 w-6" aria-hidden="true" />}
          </button>
        </div>
      </Container>

      <AnimatePresence>
        {menuOpen ? (
          <>
            <m.div
              key="backdrop"
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              transition={{ duration: 0.2 }}
              onClick={closeMenu}
              className="fixed inset-x-0 bottom-0 top-[var(--header-height)] bg-brand-950/30 lg:hidden"
              aria-hidden="true"
            />
            <m.div
              key="panel"
              id="mobile-menu"
              initial={reduceMotion ? { opacity: 0 } : { opacity: 0, y: -12 }}
              animate={{ opacity: 1, y: 0 }}
              exit={reduceMotion ? { opacity: 0 } : { opacity: 0, y: -12 }}
              transition={{ duration: 0.22, ease: [0.22, 1, 0.36, 1] }}
              className="absolute inset-x-0 top-full max-h-[calc(100dvh-var(--header-height))] overflow-y-auto border-b border-line bg-white shadow-[var(--shadow-float)] lg:hidden"
            >
              <Container className="py-4">
                <nav aria-label="Mobile">
                  <ul className="flex flex-col">
                    {mainNav.map((item, index) => {
                      const isActive = isActivePath(pathname, item.href);
                      return (
                        <li key={item.href}>
                          <Link
                            ref={index === 0 ? firstMobileLinkRef : undefined}
                            href={item.href}
                            aria-current={isActive ? "page" : undefined}
                            onClick={handleMobileNavigate}
                            className={`flex items-center justify-between rounded-lg px-3 py-3 text-base font-medium transition-colors hover:bg-mist ${
                              isActive ? "bg-mist text-brand-800" : "text-ink"
                            }`}
                          >
                            {item.label}
                            {isActive ? (
                              <span className="h-1.5 w-1.5 rounded-full bg-accent-500" aria-hidden="true" />
                            ) : null}
                          </Link>
                        </li>
                      );
                    })}
                  </ul>
                </nav>
                <div className="mt-3 border-t border-line pt-4">
                  <p className="px-3 text-sm text-muted">
                    Language: <span className="font-medium text-ink">English</span>
                    <span className="text-muted"> · more languages planned</span>
                  </p>
                  <ButtonLink
                    href={authRoutes.login}
                    onClick={handleMobileNavigate}
                    variant="secondary"
                    className="mt-4 w-full"
                    size="lg"
                    icon={<UserRound className="h-4 w-4" />}
                  >
                    Buyer Login
                  </ButtonLink>
                  <ButtonLink
                    href={routes.requestQuote}
                    onClick={handleMobileNavigate}
                    className="mt-3 w-full"
                    size="lg"
                    icon={<ArrowRight className="h-4 w-4" />}
                  >
                    Request a Quote
                  </ButtonLink>
                </div>
              </Container>
            </m.div>
          </>
        ) : null}
      </AnimatePresence>
    </header>
  );
}
