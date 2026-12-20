import type { Metadata } from "next";
import { Suspense } from "react";
import { DiscoverySession } from "@/components/discovery/session";
import { POV_SHELL, MUTED } from "@/components/pov/layout";

export const metadata: Metadata = { title: "Discovery session · Customer Lifecycle HQ" };

// One discovery session. The route param and the session are request-time data, so both are
// read inside the <Suspense> boundary (cacheComponents).
export default function Page({ params }: { params: Promise<{ id: string }> }) {
  return (
    <main className={POV_SHELL}>
      <Suspense fallback={<p className={`text-sm ${MUTED}`} aria-busy="true">Loading the session…</p>}>
        <DiscoverySession params={params} />
      </Suspense>
    </main>
  );
}
