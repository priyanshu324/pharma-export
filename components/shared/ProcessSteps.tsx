import { Reveal } from "@/components/ui/Reveal";

export type Step = { title: string; description: string };

/** Numbered, ordered process — rendered as an <ol> so the sequence is announced. */
export function ProcessSteps({ steps, columns = 4 }: { steps: Step[]; columns?: 3 | 4 | 5 }) {
  const cols = { 3: "md:grid-cols-3", 4: "sm:grid-cols-2 lg:grid-cols-4", 5: "sm:grid-cols-2 lg:grid-cols-5" }[columns];
  return (
    <ol className={`grid gap-5 ${cols}`}>
      {steps.map((step, index) => (
        <li key={step.title} className="h-full">
          <Reveal delay={(index % 5) * 0.06} className="h-full">
            <div className="relative h-full rounded-2xl border border-line bg-white p-6 shadow-[var(--shadow-card)]">
              <span
                className="flex h-10 w-10 items-center justify-center rounded-full bg-brand-800 text-sm font-bold text-white"
                aria-hidden="true"
              >
                {String(index + 1).padStart(2, "0")}
              </span>
              <h3 className="mt-5 font-semibold text-brand-900">
                <span className="sr-only">Step {index + 1}: </span>
                {step.title}
              </h3>
              <p className="mt-2 text-[0.9375rem] leading-relaxed text-muted">{step.description}</p>
            </div>
          </Reveal>
        </li>
      ))}
    </ol>
  );
}
