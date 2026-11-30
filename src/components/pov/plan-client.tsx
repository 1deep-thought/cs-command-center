"use client";

import { useEffect, useState } from "react";
import { SignInCard, SignOutButton } from "@/components/auth/sign-in";
import type { PlanView } from "@/types/pov-items";
import type { ReadinessKey } from "@/types/pov";
import { BAD, BUTTON, MUTED, SECTIONS } from "./layout";
import type { AccountOption } from "./plan-details";
import { PlanHeader } from "./plan-header";
import { Criteria, LockedBanner, PainPoints, Stakeholders, Summary, Timeline, type SectionState } from "./sections";
import { usePlanStore } from "./use-plan-store";
import { VotesMatrix } from "./votes";

/** The plan page body. Holds the plan in the browser so edits show at once and save in the background. */
export function PlanClient({
  plan: initial,
  accounts: accountsPromise,
}: {
  plan: PlanView;
  /** Resolves to the customer accounts, or null when they couldn't be read. Never rejects. */
  accounts: Promise<AccountOption[] | null>;
}) {
  // undefined = still loading.
  const [accounts, setAccounts] = useState<AccountOption[] | null | undefined>(undefined);
  useEffect(() => {
    let live = true;
    accountsPromise.then(
      (list) => live && setAccounts(list),
      () => live && setAccounts(null),
    );
    return () => {
      live = false;
    };
  }, [accountsPromise]);
  const { plan, pending, syncing, notice, dismiss, editor, resync, authNeeded, needAuth, signedIn } = usePlanStore(initial);
  const { pov, pain_points, stakeholders, criteria, milestones, links, readiness } = plan;
  const team = plan.team ?? { ae: null, se: null };
  // Changing a plan is for its Account Executive, its Solution Engineer and admins. Everyone
  // else at Delphina reads it. (The server enforces this; here it only decides what to offer.)
  const canEdit = readiness.is_owner;
  const edit = canEdit && (pov.status === "draft" || pov.status === "collaborating") ? editor : null;
  // After lock the plan itself is fixed; what is still entered is each criterion's result and
  // which milestones are done. Once decided, nothing.
  const results = canEdit && pov.status === "locked" ? editor : null;
  const showResults = pov.status === "locked" || pov.status === "decided";

  // Each section shows what the lock checks still want from it (editable plans only).
  const stale = pending > 0 || syncing;
  const state = (...keys: ReadinessKey[]): SectionState =>
    edit ? { checks: readiness.checks.filter((c) => keys.includes(c.key)), stale } : null;

  const names: Record<string, string> = {};
  for (const p of pain_points) names[p.pain_point_id] = p.title;
  for (const s of stakeholders) names[s.stakeholder_id] = s.name;
  for (const c of criteria) names[c.criterion_id] = c.statement.length > 60 ? `${c.statement.slice(0, 57)}…` : c.statement;

  return (
    <>
      <PlanHeader
        pov={pov}
        readiness={readiness}
        names={names}
        stale={stale}
        saving={pending}
        accounts={accounts}
        criteria={criteria}
        team={team}
        onTeam={editor.setTeam}
        onChanged={resync}
        onDetails={editor.patchPov}
        onAuthNeeded={needAuth}
      >
        {notice ? (
          <p role="alert" className={`mt-1.5 flex items-center justify-end gap-2 text-xs ${BAD}`}>
            {notice}
            <button type="button" onClick={dismiss} className={BUTTON}>
              Dismiss
            </button>
          </p>
        ) : null}
      </PlanHeader>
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
      <LockedBanner pov={pov} criteria={criteria} membersScore={plan.votes?.members_score ?? null} />
      <Summary plan={plan} />
      {/* Value, then proof, then who signs, then when: the order the conversation runs in. */}
      <div className={SECTIONS}>
        <PainPoints items={pain_points} links={links} currency={pov.currency} edit={edit} state={state("pain_points")} />
        <Criteria
          items={criteria}
          links={links}
          painPoints={pain_points}
          stakeholders={stakeholders}
          edit={edit}
          state={state("criteria", "links")}
          showResults={showResults}
          results={results}
          votes={plan.votes ?? null}
        />
        {plan.votes ? <VotesMatrix criteria={criteria} votes={plan.votes} /> : null}
        <Stakeholders
          items={stakeholders}
          edit={edit}
          state={state("stakeholders")}
          // Inviting is not part of the plan's content, so it stays possible after the plan locks.
          access={{ ids: plan.access ?? [], set: canEdit ? editor.setAccess : null }}
        />
        <Timeline items={milestones} edit={edit} state={state("dates")} progress={results} />
      </div>
      <div className="flex h-4 items-center justify-between gap-3">
        <p className={`min-w-0 truncate text-[11px] leading-4 ${MUTED}`}>
          {canEdit ? "" : "View only: you're not on this plan's team. Its Account Executive, Solution Engineer or an admin can make changes"}
          {edit || results ? "Changes save on Enter or when you leave a field; Esc undoes what you typed" : ""}
        </p>
        <SignOutButton variant="link" />
      </div>
    </>
  );
}
