import { Container } from "@/components/ui/Container";

/**
 * Loading placeholder shaped like an inner page (breadcrumb, title, image,
 * content cards). Used as the Suspense fallback for URL-dependent pages.
 */
export function PageSkeleton({ label = "Loading page…" }: { label?: string }) {
  const block = "animate-pulse rounded bg-mist motion-reduce:animate-none";
  return (
    <div aria-busy="true">
      <span className="sr-only">{label}</span>
      <div className="border-b border-line bg-gradient-to-b from-mist/70 via-surface to-white">
        <Container className="grid gap-10 py-12 sm:py-16 lg:grid-cols-12">
          <div className="space-y-5 lg:col-span-7">
            <div className={`h-4 w-48 ${block}`} />
            <div className={`h-12 w-full max-w-xl rounded-xl ${block}`} />
            <div className={`h-5 w-full max-w-lg ${block}`} />
            <div className={`h-5 w-2/3 max-w-md ${block}`} />
          </div>
          <div className={`aspect-[4/3] rounded-3xl lg:col-span-5 ${block}`} />
        </Container>
      </div>
      <Container className="grid gap-5 py-14 sm:grid-cols-2 lg:grid-cols-3">
        {[0, 1, 2].map((i) => (
          <div key={i} className={`h-48 rounded-2xl ${block}`} />
        ))}
      </Container>
    </div>
  );
}
