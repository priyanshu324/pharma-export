import { FlaskConical, Info, ShieldAlert, type LucideIcon } from "lucide-react";
import type { ReactNode } from "react";

type Tone = "info" | "demo" | "caution";

const tones: Record<Tone, { box: string; icon: string; Icon: LucideIcon }> = {
  info: { box: "border-brand-800/15 bg-brand-50 text-brand-900", icon: "text-brand-800", Icon: Info },
  demo: { box: "border-accent-500/30 bg-accent-100/60 text-brand-950", icon: "text-accent-700", Icon: FlaskConical },
  caution: { box: "border-amber-300/70 bg-amber-50 text-amber-950", icon: "text-amber-700", Icon: ShieldAlert },
};

type NoticeProps = {
  tone?: Tone;
  title?: string;
  children: ReactNode;
  className?: string;
};

/** Inline callout for honest disclosures: demonstration data, placeholders, limitations. */
export function Notice({ tone = "info", title, children, className = "" }: NoticeProps) {
  const { box, icon, Icon } = tones[tone];
  return (
    <div role="note" className={`flex gap-3 rounded-2xl border px-4 py-3.5 text-sm leading-relaxed sm:px-5 ${box} ${className}`}>
      <Icon className={`mt-0.5 h-5 w-5 shrink-0 ${icon}`} aria-hidden="true" />
      <div>
        {title ? <p className="font-semibold">{title}</p> : null}
        <div className={title ? "mt-0.5" : ""}>{children}</div>
      </div>
    </div>
  );
}
