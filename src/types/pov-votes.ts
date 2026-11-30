// Mirrors api/_lib/pov_votes.py. Change both together.
//
// Prospect members vote on each success criterion: how important it is while the plan is being
// agreed, and whether it was met once the plan is locked. Votes never change the plan; the
// recorded weights and score stay Delphina's, and what members say is shown beside them.

export type VoteKind = "importance" | "outcome";

/** importance: 3 must have, 2 important, 1 nice to have. outcome: 100 met, 50 partly met, 0 not met. */
export const VOTE_OPTIONS: Record<VoteKind, readonly { value: number; label: string }[]> = {
  importance: [
    { value: 3, label: "Must have" },
    { value: 2, label: "Important" },
    { value: 1, label: "Nice to have" },
  ],
  outcome: [
    { value: 100, label: "Met" },
    { value: 50, label: "Partly met" },
    { value: 0, label: "Not met" },
  ],
};

/** POST /api/guest/povs/{id}/criteria/{criterion_id}/vote. value null takes the vote back.
 * 409 "voting_closed" when that kind is not open in the plan's status. */
export interface VoteIn {
  kind: VoteKind;
  value: number | null;
}

export interface Voter {
  stakeholder_id: string;
  name: string;
}

export interface Vote {
  criterion_id: string;
  stakeholder_id: string;
  kind: VoteKind;
  value: number;
}

export interface CriterionVotes {
  criterion_id: string;
  importance_count: number;
  importance_mean: number | null;
  /** The weight the importance votes point to. Null until every criterion has a vote. */
  suggested_weight: number | null;
  outcome_count: number;
  outcome_mean: number | null;
  /** Members' average is 25 or more away from the recorded score. */
  differs: boolean;
}

export interface Votes {
  /** The prospect members who can vote, by stakeholder (never by email). */
  voters: Voter[];
  votes: Vote[];
  by_criterion: CriterionVotes[];
  /** Weighted like the recorded score. Null until every criterion that carries weight has a vote. */
  members_score: number | null;
  /** The kind that can be cast right now, if any. */
  open: VoteKind | null;
}
