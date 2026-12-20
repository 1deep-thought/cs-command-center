import type { Metadata } from "next";
import { Suspense } from "react";
import { DiscoveryRun } from "@/components/discovery/run";
import { MUTED, POV_SHELL } from "@/components/pov/layout";

export const metadata: Metadata = { title: "Discovery session · Customer Lifecycle HQ" };

// The room of one discovery session: the same page for Delfina staff and the session's
// participants. The route param and the session are request-time data, read inside <Suspense>.
export default function Page({ params }: { params: Promise<{ id: string }> }) {
  return (
    <main className={POV_SHELL}>
      <Suspense fallback={<p className={`text-sm ${MUTED}`} aria-busy="true">Opening the session…</p>}>
        <DiscoveryRun params={params} />
      </Suspense>
    </main>
  );
}
