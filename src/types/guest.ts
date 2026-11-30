// Mirrors api/_lib/pov_guest.py: what a prospect (an invited customer-side user) is sent.
// Change both together. Anything not listed here is not sent to a prospect.

import type { PovDecision, PovStatus, Team } from "./pov";
import type { EvidenceSource, SolveBucket, StakeholderRole, ValueSource } from "./pov-items";

export interface Me {
  email: string;
  kind: "delphina" | "prospect";
  is_admin: boolean;
}

export interface GuestPovListItem {
  pov_id: string;
  title: string;
  prospect_name: string;
  status: PovStatus;
  decision: PovDecision | null;
  updated_at: string;
}

export interface GuestPov {
  pov_id: string;
  title: string;
  prospect_name: string;
  status: PovStatus;
  decision: PovDecision | null;
  currency: string;
  start_date: string | null;
  end_date: string | null;
  baseline_end_date: string | null;
  go_threshold: number | null;
  no_go_threshold: number | null;
  seq: number;
  updated_at: string;
}

export interface GuestPainPoint {
  pain_point_id: string;
  title: string;
  description: string | null;
  raised_by: string | null;
  value_low_minor: number | null;
  value_high_minor: number | null;
  value_basis: string | null;
  value_source: ValueSource | null;
  /** Delphina verified the figure (not who). */
  verified: boolean;
  solve_bucket: SolveBucket | null;
  position: number | null;
  version: number;
  /** This person added it, so they may remove it. */
  mine: boolean;
}

export interface GuestCriterion {
  criterion_id: string;
  statement: string;
  target_value: number | null;
  unit: string | null;
  is_yes_no: boolean;
  weight_pct: number;
  scorer_id: string | null;
  evidence_source: EvidenceSource | null;
  result_value: number | null;
  score: number | null;
  measurement_ref: string | null;
  position: number | null;
  version: number;
  mine: boolean;
}

export interface GuestStakeholder {
  stakeholder_id: string;
  name: string;
  job_title: string | null;
  roles: StakeholderRole[];
  is_active: boolean;
  me: boolean;
}

export interface GuestMilestone {
  milestone_id: string;
  kind: "kickoff" | "checkpoint" | "readout" | "decision";
  due_date: string | null;
  completed_at: string | null;
}

export interface GuestPlan {
  pov: GuestPov;
  pain_points: GuestPainPoint[];
  stakeholders: GuestStakeholder[];
  criteria: GuestCriterion[];
  links: { criterion_id: string; pain_point_id: string }[];
  milestones: GuestMilestone[];
  /** The total only. */
  investment: { total_minor: number; currency: "USD" } | null;
  /** Their Delphina contacts. */
  team: Team;
  /** Members' votes on the success criteria (voters by stakeholder and name, never by email). */
  votes: import("./pov-votes").Votes | null;
  /** Pain points and success criteria, until the plan locks. */
  can_edit: boolean;
}

/** Guest writes: POST/PATCH/DELETE under /povs/{id}/pain-points and /criteria. Only these fields;
 * anything else is a 422. Removing is for rows with `mine` (else 403 "not_yours"). */
export interface GuestPainPointWrite {
  title?: string;
  description?: string | null;
  value_low_minor?: number | null;
  value_high_minor?: number | null;
  value_basis?: string | null;
  solve_bucket?: SolveBucket | null;
}
export interface GuestCriterionWrite {
  statement?: string;
  target_value?: number | null;
  unit?: string | null;
  is_yes_no?: boolean;
}
