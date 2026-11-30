"use client";

import { useState } from "react";
import { CELL, ROW, TABLE_FRAME } from "@/components/renewals/layout";
import { VOTE_OPTIONS, type VoteKind, type Votes } from "@/types/pov-votes";
import { DASH, plural } from "./format";
import { BUTTON, MUTED, POV_TABLE, SEG, SEG_ACTIVE, SEG_WRAP, TH, WARN } from "./layout";

// Members' votes on the success criteria. Shown to Delphina and to the prospect's own people
// alike: who said what is the point. Only an invited prospect member casts one.

/** How a signed-in prospect member votes: who they are on the plan, and the way to save a vote. */
export type Voting = { me: string; cast: (criterionId: string, kind: VoteKind, value: number | null) => void };

const label = (kind: VoteKind, value: number) => VOTE_OPTIONS[kind].find((o) => o.value === value)?.label ?? String(value);

/** One line under a criterion: this member's vote (if they can cast one) and where the group stands. */
export function VoteLine({ criterionId, statement, votes, voting }: { criterionId: string; statement: string; votes: Votes; voting: Voting | null }) {
  const summary = votes.by_criterion.find((c) => c.criterion_id === criterionId);
  const total = votes.voters.length;
  if (!summary || total === 0) return null;
  const kind = votes.open;
  const mine = voting && kind ? votes.votes.find((v) => v.criterion_id === criterionId && v.kind === kind && v.stakeholder_id === voting.me) : undefined;
  const tally = (k: VoteKind) => {
    const [count, mean] = k === "importance" ? [summary.importance_count, summary.importance_mean] : [summary.outcome_count, summary.outcome_mean];
    if (count === 0) return k === kind ? `No votes yet (${total} can vote)` : null;
    const what = k === "importance" ? `Importance ${mean} of 3` : `Members say ${mean} of 100`;
    return `${what} · ${count} of ${total} voted`;
  };
  // Once voting has moved on (or closed), show the latest kind anyone voted in.
  const shown: VoteKind = kind ?? (summary.outcome_count > 0 ? "outcome" : "importance");
  const text = tally(shown);
  return (
    <span className={`flex min-h-6 flex-wrap items-center gap-x-2 gap-y-1 text-xs ${MUTED}`}>
      {voting && kind ? (
        <span className={SEG_WRAP} role="group" aria-label={`Your vote on ${statement}`}>
          {VOTE_OPTIONS[kind].map((o) => (
            <button
              key={o.value}
              type="button"
              aria-pressed={mine?.value === o.value}
              // Clicking your own vote again takes it back.
              onClick={() => voting.cast(criterionId, kind, mine?.value === o.value ? null : o.value)}
              className={`${SEG} ${mine?.value === o.value ? SEG_ACTIVE : ""}`}
            >
              {o.label}
            </button>
          ))}
        </span>
      ) : null}
      {text ? <span className="tabular-nums">{text}</span> : null}
      {summary.differs ? <span className={WARN}>Differs from the recorded result</span> : null}
    </span>
  );
}

/** Everyone's votes: one row per criterion, one column per member. */
export function VotesMatrix({ criteria, votes }: { criteria: { criterion_id: string; statement: string }[]; votes: Votes }) {
  const [open, setOpen] = useState(false);
  if (votes.voters.length === 0 || criteria.length === 0) return null;
  const cast = votes.votes.length;
  const kinds: VoteKind[] = votes.votes.some((v) => v.kind === "outcome") || votes.open !== "importance" ? ["importance", "outcome"] : ["importance"];
  const cell = (criterionId: string, stakeholderId: string) =>
    kinds
      .map((k) => votes.votes.find((v) => v.criterion_id === criterionId && v.stakeholder_id === stakeholderId && v.kind === k))
      .filter((v) => v !== undefined)
      .map((v) => label(v.kind, v.value))
      .join(" · ");
  return (
    <div className="flex flex-col gap-1.5">
      <div className="flex h-7 items-center gap-3 text-xs">
        <button type="button" aria-expanded={open} onClick={() => setOpen((v) => !v)} className={BUTTON}>
          {open ? "Hide everyone's votes" : "Show everyone's votes"}
        </button>
        <span className={MUTED}>
          {cast === 0 ? "No votes yet" : `${cast} ${plural(cast, "vote")} from ${votes.voters.length} ${plural(votes.voters.length, "member")}`}
          {votes.members_score !== null ? ` · Members' score ${votes.members_score} of 100` : ""}
        </span>
      </div>
      {open ? (
        <div className={`${TABLE_FRAME} overflow-x-auto`}>
          <table className={POV_TABLE}>
            <thead>
              <tr>
                <th scope="col" className={TH}>
                  Criterion
                </th>
                {votes.voters.map((voter) => (
                  <th key={voter.stakeholder_id} scope="col" className={TH}>
                    {voter.name}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {criteria.map((c) => (
                <tr key={c.criterion_id} className={ROW}>
                  <th scope="row" className={`${CELL} truncate text-left font-medium`} title={c.statement}>
                    {c.statement}
                  </th>
                  {votes.voters.map((voter) => (
                    <td key={voter.stakeholder_id} className={`${CELL} text-xs`}>
                      {cell(c.criterion_id, voter.stakeholder_id) || <span className={MUTED}>{DASH}</span>}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
    </div>
  );
}
