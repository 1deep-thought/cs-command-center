import type { Metadata } from "next";
import { Suspense } from "react";
import { DiscoveryList } from "@/components/discovery/list";
import { POV_SHELL, MUTED } from "@/components/pov/layout";

export const metadata: Metadata = { title: "Discovery · Customer Lifecycle HQ" };

// Discovery sessions (Delfina staff). The list reads an uncached API, so it streams in.
export default function Page() {
  return (
    <main className={POV_SHELL}>
      <Suspense fallback={<p className={`text-sm ${MUTED}`} aria-busy="true">Loading discovery sessions…</p>}>
        <DiscoveryList />
      </Suspense>
    </main>
  );
}
