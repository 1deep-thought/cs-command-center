"use client";

import Link from "next/link";
import { useEffect } from "react";
import { SignInCard, SignOutButton } from "@/components/auth/sign-in";
import { CELL, HEADER_ROW, ROW } from "@/components/renewals/layout";
import type { GuestPlan, GuestPovListItem } from "@/types/guest";
import { formatDate, localPart } from "./format";
import { adaptGuestRow, guestToPlan } from "./guest-adapt";
import { BAD, BUTTON, LINK, MUTED, SECTIONS, STICKY_HEAD } from "./layout";
import { ListFrame } from "./list-view";
import { Criteria, LockedBanner, PainPoints, Stakeholders, Summary, Timeline } from "./sections";
import { StatusBadge } from "./status-badge";
import { usePlanStore } from "./use-plan-store";
import { VotesMatrix, type Voting } from "./votes";

// What a prospect (an invited customer-side user) sees. They read their plan, describe pain
// points and success criteria until it locks, and nothing else. The server decides all of
// that; these screens only leave out what a prospect has no use for.

/** Marks the page as a prospect's, so the app bar hides the Delphina-only tabs. */
export function GuestMark() {
  useEffect(() => {
    document.documentElement.dataset.guest = "1";
    return () => {
      delete document.documentElement.dataset.guest;
    };
  }, []);
  return null;
}

const TITLE = "text-[15px] leading-7 font-semibold tracking-tight text-zinc-900 dark:text-zinc-50";
const COLUMNS = [
  { label: "PoV", align: "text-left" },
  { label: "Status", width: 140, align: "text-left" },
  { label: "Updated", width: 120, align: "text-right" },
];

export function GuestList({ povs }: { povs: GuestPovListItem[] }) {
  return (
    <>
      <GuestMark />
      <header className={HEADER_ROW}>
        <h1 className={TITLE}>Your Proof of Value plans</h1>
      </header>
      <ListFrame columns={COLUMNS}>
        {povs.length === 0 ? (
          <tr className={ROW}>
            <td colSpan={COLUMNS.length} className={`${CELL} ${MUTED}`}>
              No plan is open to you right now. Your Delphina contact can tell you when it is.
            </td>
          </tr>
        ) : null}
        {povs.map((pov) => (
          <tr key={pov.pov_id} className={ROW}>
            <td className={`${CELL} truncate`}>
              <Link href={`/pov/${pov.pov_id}`} className={`font-medium ${LINK}`}>
                {pov.title}
              </Link>
              <span className={`ml-2 text-xs ${MUTED}`}>{pov.prospect_name}</span>
            </td>
            <td className={CELL}>
              <StatusBadge status={pov.status} decision={pov.decision} />
            </td>
            <td className={`${CELL} text-right tabular-nums`}>{formatDate(pov.updated_at)}</td>
          </tr>
        ))}
      </ListFrame>
      <div className="flex h-4 items-center justify-end">
        <SignOutButton variant="link" />
      </div>
    </>
  );
}

export function GuestPlanClient({ plan: guest }: { plan: GuestPlan }) {
  const povId = guest.pov.pov_id;
  const { plan, pending, notice, dismiss, editor, authNeeded, signedIn } = usePlanStore(guestToPlan(guest), {
    base: `/api/guest/povs/${povId}`,
    adaptPlan: guestToPlan,
    adaptRow: adaptGuestRow,
  });
  const { pov, pain_points, stakeholders, criteria, milestones, links, team } = plan;
  // Pain points and success criteria are theirs to shape while the plan is being agreed.
  const edit = pov.status === "collaborating" ? editor : null;
  const showResults = pov.status === "locked" || pov.status === "decided";
  const me = stakeholders.find((s) => (s as { me?: boolean }).me)?.stakeholder_id ?? null;
  const votes = plan.votes;
  // An invited member votes while a kind is open: importance before lock, outcome after.
  const voting: Voting | null =
    me && votes?.open ? { me, cast: (criterionId, kind, value) => editor.vote(criterionId, me, kind, value) } : null;

  return (
    <>
      <GuestMark />
      <div className={STICKY_HEAD}>
        <header className={HEADER_ROW}>
          <div className="flex min-w-0 items-center gap-2.5">
            <Link href="/pov" className={`text-xs ${LINK}`}>
              Your plans
            </Link>
            <h1 className={`max-w-[40ch] truncate ${TITLE}`} title={pov.title}>
              {pov.title}
            </h1>
            <span className={`truncate text-xs ${MUTED}`}>{pov.prospect_name}</span>
            <StatusBadge status={pov.status} decision={pov.decision} />
          </div>
          <span className={`ml-auto truncate text-xs ${MUTED}`}>
            {team.ae || team.se ? "Your Delphina team: " : ""}
            {team.ae ? (
              <>
                Account Executive{" "}
                <a href={`mailto:${team.ae}`} className={LINK}>
                  {localPart(team.ae)}
                </a>
              </>
            ) : null}
            {team.ae && team.se ? " · " : ""}
            {team.se ? (
              <>
                Solution Engineer{" "}
                <a href={`mailto:${team.se}`} className={LINK}>
                  {localPart(team.se)}
                </a>
              </>
            ) : null}
          </span>
        </header>
        {notice ? (
          <p role="alert" className={`mt-1.5 flex items-center justify-end gap-2 text-xs ${BAD}`}>
            {notice}
            <button type="button" onClick={dismiss} className={BUTTON}>
              Dismiss
            </button>
          </p>
        ) : null}
      </div>
      {authNeeded ? (
        <div role="alert">
          <SignInCard
            expired
            message={
              pending > 0
                ? `Nothing is lost. Sign in again and your ${pending === 1 ? "change" : `${pending} changes`} will be saved.`
                : "Sign in again to carry on. Nothing was lost."
            }
            onSignedIn={signedIn}
          />
        </div>
      ) : null}
      <LockedBanner pov={pov} criteria={criteria} guest membersScore={votes?.members_score ?? null} />
      <Summary plan={plan} />
      <div className={SECTIONS}>
        <PainPoints items={pain_points} links={links} currency={pov.currency} edit={edit} state={null} guest />
        <Criteria
          items={criteria}
          links={links}
          painPoints={pain_points}
          stakeholders={stakeholders}
          edit={edit}
          state={null}
          showResults={showResults}
          guest
          votes={votes}
          voting={voting}
        />
        {votes ? <VotesMatrix criteria={criteria} votes={votes} /> : null}
        <Stakeholders items={stakeholders} edit={null} state={null} guest />
        <Timeline items={milestones} edit={null} state={null} />
      </div>
      <div className="flex h-4 items-center justify-between gap-3">
        <p className={`min-w-0 truncate text-[11px] leading-4 ${MUTED}`}>
          {edit
            ? "You can add and edit pain points and success criteria until the plan is locked. Changes save on Enter or when you leave a field"
            : voting
              ? "The plan is locked. Vote on whether each success criterion was met"
              : "This plan is locked, so it can no longer be changed"}
        </p>
        <SignOutButton variant="link" />
      </div>
    </>
  );
}
