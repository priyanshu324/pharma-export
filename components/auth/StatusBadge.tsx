import { statusLabels } from "@/lib/auth/options";
import type { VerificationStatus } from "@/lib/auth/types";

const tones: Record<VerificationStatus, string> = {
  pending: "bg-amber-50 text-amber-900 ring-amber-300/70",
  info_requested: "bg-brand-50 text-brand-900 ring-brand-800/20",
  approved: "bg-emerald-50 text-emerald-900 ring-emerald-300",
  rejected: "bg-red-50 text-red-900 ring-red-300",
  suspended: "bg-slate-100 text-slate-900 ring-slate-300",
};

export function StatusBadge({ status }: { status: VerificationStatus }) {
  return (
    <span className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-semibold ring-1 ring-inset ${tones[status]}`}>
      <span className="h-1.5 w-1.5 rounded-full bg-current" aria-hidden="true" />
      {statusLabels[status]}
    </span>
  );
}
