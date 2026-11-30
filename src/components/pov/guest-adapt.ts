import type { GuestPlan } from "@/types/guest";
import type { PlanView } from "@/types/pov-items";

// A prospect is sent a smaller plan (see src/types/guest.ts). The plan screens were written for
// the staff shape, so this fills the fields a prospect is not given with blanks. Nothing here
// adds information: it only reshapes what the guest API sent.

const STAMP = { created_by: null, updated_by: null } as const;

/** One saved pain point or criterion, as the guest API returns it. */
export function adaptGuestRow(kind: string, row: Record<string, unknown>): Record<string, unknown> {
  const at = new Date(0).toISOString();
  const base = { ...STAMP, created_at: at, updated_at: at, ...row };
  if (kind !== "pain_point") return base;
  // "Verified by —" would read as a gap: say who, at the level a prospect is told.
  return { ...base, verified_by: row.verified === true ? "Delphina" : null, verified_at: null };
}

export function guestToPlan(data: unknown): PlanView {
  const g = data as GuestPlan;
  const pov = g.pov;
  const rows = <T extends object>(kind: string, list: T[]) =>
    list.map((r) => ({ pov_id: pov.pov_id, ...adaptGuestRow(kind, r as Record<string, unknown>) }));
  return {
    pov: {
      ...pov,
      prospect_domain: null,
      owner_email: "",
      account_id: null,
      version: 0,
      created_by: null,
      created_at: pov.updated_at,
      updated_by: null,
    },
    pain_points: rows("pain_point", g.pain_points),
    stakeholders: rows("stakeholder", g.stakeholders).map((s) => ({ ...s, email: null })),
    criteria: rows("criterion", g.criteria),
    links: g.links,
    milestones: rows("milestone", g.milestones).map((m) => ({ ...m, position: null, version: 0 })),
    // A prospect has no readiness checklist and moves nothing: an empty one keeps the screens simple.
    readiness: { pov_id: pov.pov_id, status: pov.status, seq: pov.seq, ready: false, passed: 0, total: 0, checks: [], is_owner: false, allowed_transitions: [] },
    investment: g.investment ? { ...g.investment, days: null, se_hours: null, ae_hours: null } : null,
    team: g.team,
    access: [],
    votes: g.votes ?? null,
  } as unknown as PlanView;
}
