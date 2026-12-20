import type { Metadata } from "next";
import { Suspense } from "react";
import { DiscoveryReview } from "@/components/discovery/review";
import { MUTED } from "@/components/pov/layout";

export const metadata: Metadata = { title: "Discovery review · Customer Lifecycle HQ" };

// The outcome of one discovery session: the 2x2, what is taken forward, and every point. The
// same page for Delfina staff and the session's participants; made to be printed or shared.
export default function Page({ params }: { params: Promise<{ id: string }> }) {
  return (
    <main className="mx-auto flex w-full max-w-[960px] flex-col gap-6 px-6 py-6 print:max-w-none print:px-0 print:py-0">
      <Suspense fallback={<p className={`text-sm ${MUTED}`} aria-busy="true">Putting the review together…</p>}>
        <DiscoveryReview params={params} />
      </Suspense>
    </main>
  );
}
