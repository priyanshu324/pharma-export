import Link from "next/link";
import { ArrowRight, Lock } from "lucide-react";

import { StatusBadge } from "@/components/auth/StatusBadge";
import { authRoutes } from "@/lib/auth/options";
import type { Me } from "@/lib/auth/types";

/** Shown instead of portal content when the backend refuses access (not approved, suspended, wrong role). */
export function PortalLocked({ me, message }: { me: Me; message: string }) {
  return (
    <div className="mx-auto max-w-xl rounded-3xl border border-line bg-white p-8 text-center shadow-[var(--shadow-card)]">
      <span className="mx-auto flex h-12 w-12 items-center justify-center rounded-2xl bg-mist text-brand-800">
        <Lock className="h-6 w-6" aria-hidden="true" />
      </span>
      <h2 className="mt-4 text-xl font-bold text-brand-900">The buyer portal is locked</h2>
      <p className="mt-2 text-sm leading-relaxed text-muted">{message}</p>
      {me.organization ? (
        <div className="mt-4 flex justify-center">
          <StatusBadge status={me.organization.verification_status} />
        </div>
      ) : null}
      <Link
        href={me.user.is_staff ? authRoutes.admin : authRoutes.account}
        className="mt-6 inline-flex items-center gap-1.5 font-semibold text-brand-800 underline-offset-2 hover:underline"
      >
        {me.user.is_staff ? "Go to the admin area" : "View your verification status"}{" "}
        <ArrowRight className="h-4 w-4" aria-hidden="true" />
      </Link>
    </div>
  );
}
