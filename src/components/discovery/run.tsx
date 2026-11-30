import Link from "next/link";
import { NoAccessCard, SignInCard } from "@/components/auth/sign-in";
import { CARD, LINK, MUTED } from "@/components/pov/layout";
import { AuthRequiredError, NotAuthorizedError } from "@/lib/auth";
import { getLiveSession } from "@/lib/guest-api";
import type { LiveView } from "@/types/discovery";
import { RunClient } from "./run-client";

// Async server component: reads the route param and an uncached API fetch, so it must render
// inside <Suspense>. The first read comes with the page; the screen then keeps itself current.
export async function DiscoveryRun({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  let live: LiveView | null;
  try {
    live = await getLiveSession(id);
  } catch (error) {
    if (error instanceof AuthRequiredError) return <SignInCard expired={error.expired} />;
    if (error instanceof NotAuthorizedError) return <NoAccessCard />;
    throw error;
  }
  if (live === null) {
    return (
      <div className={CARD} role="alert">
        <p className="text-[13px] font-medium text-zinc-900 dark:text-zinc-100">No such session</p>
        <p className={`mt-1 text-xs ${MUTED}`}>
          It may have been removed, the link may be wrong, or you may be signed in with a different email than the one
          you were invited with.{" "}
          <Link href="/discovery" className={LINK}>
            Your discovery sessions
          </Link>
        </p>
      </div>
    );
  }
  return <RunClient key={live.session_id} initial={live} />;
}
