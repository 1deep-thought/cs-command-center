import Link from "next/link";
import { redirect } from "next/navigation";
import { SignInCard } from "@/components/auth/sign-in";
import { CARD, LINK, MUTED } from "@/components/pov/layout";
import { AuthRequiredError, NotAuthorizedError } from "@/lib/auth";
import { getSession } from "@/lib/discovery-api";
import { getPlan } from "@/lib/pov-api";
import type { Participant, SessionView } from "@/types/discovery";
import { SessionPrepare } from "./session-prepare";

// Async server component: reads the route param and an uncached API fetch, so it must render
// inside <Suspense>.
export async function DiscoverySession({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  let session: SessionView | null = null;
  let notStaff = false;
  try {
    session = await getSession(id);
  } catch (error) {
    if (error instanceof AuthRequiredError) return <SignInCard expired={error.expired} />;
    if (!(error instanceof NotAuthorizedError)) throw error;
    notStaff = true;
  }
  // Preparing is Delphina's. Anyone else goes to the session's room, which checks their place in it.
  if (notStaff) redirect(/^[A-Za-z0-9_-]{1,64}$/.test(id) ? `/discovery/${id}/run` : "/discovery");
  if (session === null) {
    return (
      <div className={CARD} role="alert">
        <p className="text-[13px] font-medium text-zinc-900 dark:text-zinc-100">No such session</p>
        <p className={`mt-1 text-xs ${MUTED}`}>
          It may have been removed, or the link is wrong.{" "}
          <Link href="/discovery" className={LINK}>
            All discovery sessions
          </Link>
        </p>
      </div>
    );
  }
  // For a prospect's session: the people already invited to that PoV, offered as a starting
  // list of participants. Optional, so a problem reading the plan never blocks the page.
  let invited: Participant[] = [];
  if (session.pov_id) {
    try {
      const plan = await getPlan(session.pov_id);
      const access = new Set(plan?.access ?? []);
      invited = (plan?.stakeholders ?? [])
        .filter((s) => access.has(s.stakeholder_id) && s.is_active && s.email)
        .map((s) => ({ email: (s.email ?? "").toLowerCase(), name: s.name }));
    } catch {
      invited = [];
    }
  }
  // Keyed on the session so moving between sessions never carries one session's edits into another.
  return <SessionPrepare key={session.session_id} session={session} invited={invited} />;
}
