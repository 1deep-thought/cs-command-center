import type { Metadata } from "next";
import { Suspense } from "react";
import { PovReadout } from "@/components/pov/readout";

export const metadata: Metadata = { title: "PoV readout · Customer Lifecycle HQ" };

// The readout of one PoV: a print-ready report of how it went. The route param and the plan
// are request-time data, so both are read inside the <Suspense> boundary (cacheComponents).
export default function Page({ params }: { params: Promise<{ id: string }> }) {
  return (
    <main className="mx-auto flex w-full max-w-[860px] flex-col gap-6 px-6 py-6 print:max-w-none print:px-0 print:py-0">
      <Suspense
        fallback={
          <p className="text-sm text-zinc-500 dark:text-zinc-400" aria-busy="true">
            Putting the readout together…
          </p>
        }
      >
        <PovReadout params={params} />
      </Suspense>
    </main>
  );
}
