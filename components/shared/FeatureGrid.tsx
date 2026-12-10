import type { LucideIcon } from "lucide-react";

import { Reveal } from "@/components/ui/Reveal";

export type Feature = { title: string; description: string; icon: LucideIcon };

/** Icon cards in a responsive grid; same card styling as the homepage value cards. */
export function FeatureGrid({ items, columns = 3 }: { items: Feature[]; columns?: 2 | 3 | 4 }) {
  const cols = { 2: "sm:grid-cols-2", 3: "sm:grid-cols-2 lg:grid-cols-3", 4: "sm:grid-cols-2 lg:grid-cols-4" }[columns];
  return (
    <ul className={`grid gap-5 ${cols}`}>
      {items.map(({ title, description, icon: Icon }, index) => (
        <li key={title}>
          <Reveal delay={(index % 4) * 0.06} className="h-full">
            <article className="group relative h-full overflow-hidden rounded-2xl border border-line bg-white p-6 shadow-[var(--shadow-card)] transition-[transform,box-shadow,border-color] duration-300 ease-out hover:-translate-y-1 hover:border-accent-300 hover:shadow-[var(--shadow-card-hover)] motion-reduce:hover:translate-y-0">
              <span
                className="absolute inset-x-6 top-0 h-0.5 origin-left scale-x-0 rounded-full bg-accent-500 transition-transform duration-300 group-hover:scale-x-100"
                aria-hidden="true"
              />
              <span className="flex h-12 w-12 items-center justify-center rounded-xl bg-mist text-brand-800 transition-colors duration-300 group-hover:bg-brand-800 group-hover:text-white">
                <Icon className="h-6 w-6" strokeWidth={1.75} aria-hidden="true" />
              </span>
              <h3 className="mt-5 text-lg font-semibold text-brand-900">{title}</h3>
              <p className="mt-2 text-[0.9375rem] leading-relaxed text-muted">{description}</p>
            </article>
          </Reveal>
        </li>
      ))}
    </ul>
  );
}
