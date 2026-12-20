"use client";

import type { VoteKind } from "@/types/pov-votes";
import { useCallback, useEffect, useRef, useState } from "react";
import type { PovOwnerView, Team } from "@/types/pov";
import type { PlanView } from "@/types/pov-items";

// Optimistic editing for one plan. A change shows at once and is saved in the background.
// Saves go ONE AT A TIME, in order: every write touches the same PoV row in BigQuery, so
// overlapping saves would collide. Edits to a row that is still waiting to be sent are merged
// into one request. If a save is refused, the changes still waiting are dropped and the plan is
// re-read from the server, so the page never shows something that was not saved.
// The one exception is an expired session: saving pauses with every change kept, and carries on
// once the person has signed in again.

export type Kind = "pain_point" | "stakeholder" | "criterion" | "milestone";
type Fields = Record<string, unknown>;
type Row = Fields & { version: number };

const KINDS: Record<Kind, { list: "pain_points" | "stakeholders" | "criteria" | "milestones"; id: string; segment: string; noun: string }> = {
  pain_point: { list: "pain_points", id: "pain_point_id", segment: "pain-points", noun: "pain point" },
  stakeholder: { list: "stakeholders", id: "stakeholder_id", segment: "stakeholders", noun: "stakeholder" },
  criterion: { list: "criteria", id: "criterion_id", segment: "criteria", noun: "criterion" },
  milestone: { list: "milestones", id: "milestone_id", segment: "milestones", noun: "date" },
};

type Request = { method: "POST" | "PATCH" | "DELETE"; path: string; body?: Fields };
type Op = {
  key: string; // patches to the same row share a key and are merged while they wait
  what: string; // for the message if the save is refused
  request: (version: (id: string) => number) => Request;
  /** Fold the server's answer into the plan. `overlay` = fields with newer edits still waiting. */
  applied?: (plan: PlanView, data: unknown, overlay: Fields) => PlanView;
  changes?: Fields; // patch payload (merged)
  local?: Fields; // the same edit as view fields
  inFlight?: boolean;
  retried?: boolean;
};

export interface Editor {
  /** `body` is the create request without op_id; `local` are the fields to show meanwhile. Returns the new row's id. */
  create(kind: Kind, body: Fields, local: Fields): string;
  /** `local` defaults to `changes`; pass it when the request field is not a view field. */
  patch(kind: Kind, id: string, changes: Fields, local?: Fields): void;
  remove(kind: Kind, id: string): void;
  link(criterionId: string, painPointId: string): void;
  unlink(criterionId: string, painPointId: string): void;
  /** Change the plan's own details (title, prospect, linked account, owner). */
  patchPov(changes: Fields): void;
  /** Assign (or, with null, clear) the plan's Account Executive, Solution Engineer, or both.
   * Both go in one request: the first change may end this person's right to make the second. */
  setTeam(changes: Partial<Team>): void;
  /** Let a stakeholder sign in to this plan as a prospect user (true), or take that away (false). */
  setAccess(stakeholderId: string, on: boolean): void;
  /** A prospect member's own vote on a criterion (null takes it back). `me`: their stakeholder id. */
  vote(criterionId: string, me: string, kind: VoteKind, value: number | null): void;
  warn(text: string): void;
}

const RESYNC_ATTEMPTS = 3;

const RULE_TEXT: Record<string, string> = {
  invalid_milestone_order: "Dates must run kickoff, checkpoint, readout, decision.",
  invalid_exercise_length: "Kickoff to decision must be 14 to 60 days.",
  invalid_value_range: "A value needs both a low and a high figure, with high at least as large as low.",
  verification_needs_value_and_basis: "To verify a value, give it a range and say what it is based on.",
  results_need_locked_plan: "Results are entered once the plan is locked.",
  results_separately: "Results are saved on their own, not together with changes to the plan.",
  not_staff: "That person doesn't have access to Customer Lifecycle HQ yet, so they can't be assigned.",
  value_is_verified: "Delfina has verified this value. Ask your Delfina contact to change it.",
  stakeholder_has_no_email: "Give this person an email address first; that is what they sign in with.",
  stakeholder_left: "This person is marked as having left the deal.",
  is_delfina_staff: "That email belongs to someone at Delfina. Delfina people are assigned as Account Executive or Solution Engineer instead.",
  cannot_check_staff: "The email couldn't be checked just now. Try again in a moment.",
  owner_not_staff: "That person doesn't have access to Customer Lifecycle HQ yet, so they can't own a plan.",
};
const CONFLICT_TEXT: Record<string, string> = {
  version_conflict: "someone else changed it first. Their version is shown now.",
  plan_frozen: "that part of the plan can no longer be changed.",
  owner_only: "only the plan's owner or an admin can hand it over.",
  limit_reached: "this plan already has the maximum number.",
  duplicate_kind: "that date is already set.",
  voting_closed: "voting on that is closed now.",
};

async function refusal(res: Response): Promise<string> {
  const data = (await res.json().catch(() => null)) as Fields | null;
  if (res.status === 403) {
    if (data?.detail === "owner_only") return CONFLICT_TEXT.owner_only;
    if (data?.detail === "not_yours") return "you can remove only what you added yourself.";
    if (data?.detail === "not_assigned") return "only the plan's Account Executive, Solution Engineer or an admin can change it.";
    return "this account isn't allowed to change it.";
  }
  if (res.status === 409 && typeof data?.code === "string") return CONFLICT_TEXT[data.code] ?? "it conflicts with the saved plan.";
  if (res.status === 422) return typeof data?.detail === "string" ? (RULE_TEXT[data.detail] ?? "that value isn't allowed.") : "that value isn't allowed.";
  if (res.status === 404) return "that row no longer exists.";
  return "the server didn't confirm it.";
}

function mapRows(plan: PlanView, kind: Kind, fn: (rows: Row[]) => Row[]): PlanView {
  const { list } = KINDS[kind];
  return { ...plan, [list]: fn(plan[list] as unknown as Row[]) } as PlanView;
}

export interface StoreOptions {
  /** Where saves and re-reads go. Default: the staff PoV API for this plan. */
  base?: string;
  /** Turn the re-read plan into the shape these screens use (the guest API returns a smaller one). */
  adaptPlan?: (data: unknown) => PlanView;
  /** The same for one saved row. */
  adaptRow?: (kind: Kind, row: Record<string, unknown>) => Record<string, unknown>;
}

export function usePlanStore(initial: PlanView, options?: StoreOptions) {
  const povId = initial.pov.pov_id;
  // Staff talk to the PoV API. A prospect's page passes the guest API instead, with the adapters
  // turning its (smaller) answers into the shapes these screens use. Read once: they never change.
  const [{ base, adaptPlan, adaptRow }] = useState(() => ({
    base: options?.base ?? `/api/pov/${povId}`,
    adaptPlan: options?.adaptPlan,
    adaptRow: options?.adaptRow,
  }));
  const [plan, setPlan] = useState(initial);
  const [pending, setPending] = useState(0);
  const [syncing, setSyncing] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [authNeeded, setAuthNeeded] = useState(false);

  const planRef = useRef(initial);
  const queue = useRef<Op[]>([]);
  const running = useRef(false);
  const edits = useRef(0);
  const versions = useRef(new Map<string, number>());
  const syncs = useRef(0);
  const povVersion = useRef(initial.pov.version);
  const paused = useRef(false); // session expired: nothing is sent until the person signs in again

  const needAuth = useCallback(() => {
    paused.current = true;
    setAuthNeeded(true);
  }, []);

  const update = useCallback((fn: (plan: PlanView) => PlanView) => {
    planRef.current = fn(planRef.current);
    setPlan(planRef.current);
  }, []);

  const resync = useCallback(async () => {
    const stamp = edits.current;
    syncs.current += 1;
    setSyncing(true);
    try {
      for (let attempt = 1; attempt <= RESYNC_ATTEMPTS; attempt += 1) {
        let status = 0;
        try {
          const res = await fetch(`${base}/plan`, { cache: "no-store" });
          status = res.status;
          if (res.ok) {
            const body: unknown = await res.json();
            const fresh = adaptPlan ? adaptPlan(body) : (body as PlanView);
            // Only when nothing was edited meanwhile: a newer edit must not be painted over.
            // (Then the save queue is running, and it re-reads the plan again when it drains.)
            if (edits.current === stamp && queue.current.length === 0) {
              versions.current.clear();
              povVersion.current = fresh.pov.version;
              planRef.current = fresh;
              setPlan(fresh);
            }
            return;
          }
        } catch {
          // Network error: try again below.
        }
        if (status === 401) {
          needAuth();
          return;
        }
        if (attempt < RESYNC_ATTEMPTS) await new Promise((resolve) => setTimeout(resolve, 1500 * attempt));
      }
      setNotice("Couldn't re-read the plan from the server. Reload the page to be sure you are looking at what is saved.");
    } finally {
      syncs.current -= 1;
      if (syncs.current === 0) setSyncing(false); // overlapping re-reads: wait for the last one
    }
  }, [base, adaptPlan, needAuth]);

  const run = useCallback(async () => {
    if (running.current || paused.current) return;
    running.current = true;
    const version = (id: string) => {
      const known = versions.current.get(id);
      if (known !== undefined) return known;
      const p = planRef.current;
      const row = [...p.pain_points, ...p.stakeholders, ...p.criteria, ...p.milestones].find((r) =>
        Object.values(r as unknown as Fields).includes(id),
      );
      return row?.version ?? 1;
    };
    while (queue.current.length > 0) {
      const op = queue.current[0];
      op.inFlight = true;
      const req = op.request(version);
      let failure: string | null = null;
      let saved = false;
      let data: unknown = null;
      try {
        const res = await fetch(`${base}${req.path}`, {
          method: req.method,
          headers: req.body ? { "Content-Type": "application/json" } : undefined,
          body: req.body ? JSON.stringify(req.body) : undefined,
        });
        if (res.ok) {
          saved = true;
          data = res.status === 204 ? null : await res.json().catch(() => null);
        } else if (res.status === 401) {
          // Not saved and not refused: keep this change and everything behind it, and wait.
          op.inFlight = false;
          needAuth();
          break;
        } else if (res.status === 409 && op.key === "patch:pov" && !op.retried) {
          // The plan's own version also moves when it changes status (Start, Lock), and those
          // requests don't go through this queue. Take the version the server reports and send
          // the details once more; a second refusal is reported like any other.
          const body = (await res.json().catch(() => null)) as { code?: string; current?: { version?: number } } | null;
          if (body?.code === "version_conflict" && typeof body.current?.version === "number") {
            povVersion.current = body.current.version;
            op.retried = true;
            op.inFlight = false;
            continue;
          }
          failure = (body?.code && CONFLICT_TEXT[body.code]) || "it conflicts with the saved plan.";
        } else {
          failure = await refusal(res);
        }
      } catch {
        failure = "the server couldn't be reached.";
      }
      if (saved) {
        queue.current.shift();
        const overlay: Fields = {};
        for (const waiting of queue.current) if (waiting.key === op.key && waiting.local) Object.assign(overlay, waiting.local);
        try {
          if (op.applied) update((p) => op.applied!(p, data, overlay));
        } catch {
          // The save went through; the re-read after the queue drains puts the screen right.
        }
      }
      if (failure !== null) {
        const dropped = queue.current.length - 1;
        queue.current = [];
        versions.current.clear(); // versions learned from rows that are about to be re-read
        setNotice(
          `Couldn't save ${op.what}: ${failure}` +
            (dropped > 0 ? ` ${dropped} later ${dropped === 1 ? "change was" : "changes were"} not saved either.` : ""),
        );
      }
      setPending(queue.current.length);
    }
    running.current = false;
    if (paused.current) return;
    await resync(); // readiness, the change counter and anything a colleague changed
  }, [base, resync, update, needAuth]);

  /** The person signed in again: send what was waiting (or just re-read the plan). */
  const signedIn = useCallback(() => {
    paused.current = false;
    setAuthNeeded(false);
    void run();
  }, [run]);

  const enqueue = useCallback(
    (op: Op) => {
      edits.current += 1;
      // Marking a value verified is its own save: merged with a change to the figures it would
      // verify the new figures, where the server would otherwise void the verification.
      const mergeable = (c?: Fields) => c !== undefined && !("value_source" in c);
      const waiting = mergeable(op.changes)
        ? queue.current.find((q) => q.key === op.key && !q.inFlight && mergeable(q.changes))
        : undefined;
      if (waiting) {
        Object.assign(waiting.changes!, op.changes);
        Object.assign(waiting.local!, op.local);
      } else {
        queue.current.push(op);
      }
      setPending(queue.current.length);
      void run();
    },
    [run],
  );

  // Leaving with saves still in flight would lose them.
  useEffect(() => {
    if (pending === 0) return;
    const guard = (event: BeforeUnloadEvent) => event.preventDefault();
    window.addEventListener("beforeunload", guard);
    return () => window.removeEventListener("beforeunload", guard);
  }, [pending]);

  const [editor] = useState<Editor>(() => {
    const replace = (kind: Kind, id: string) => (p: PlanView, data: unknown, overlay: Fields) => {
      const raw = data as Row | null;
      if (!raw) return p;
      const server = adaptRow ? (adaptRow(kind, raw) as Row) : raw;
      versions.current.set(id, server.version);
      return mapRows(p, kind, (rows) => rows.map((r) => (r[KINDS[kind].id] === id ? { ...server, ...overlay } : r)));
    };
    const label = (kind: Kind, id: string) => {
      const row = (planRef.current[KINDS[kind].list] as unknown as Row[]).find((r) => r[KINDS[kind].id] === id);
      const name = row && (row.title ?? row.name ?? row.statement ?? row.kind);
      return typeof name === "string" ? `${KINDS[kind].noun} “${name.length > 40 ? `${name.slice(0, 37)}…` : name}”` : `the ${KINDS[kind].noun}`;
    };
    return {
      create(kind, body, local) {
        const { id: idField, segment, noun } = KINDS[kind];
        const id = crypto.randomUUID(); // the server uses the op_id as the row's id, so we know it up front
        const now = new Date().toISOString();
        const row: Row = {
          pov_id: povId, position: null, created_by: null, updated_by: null, created_at: now, updated_at: now,
          ...local, [idField]: id, version: 1,
        };
        update((p) => mapRows(p, kind, (rows) => [...rows, row]));
        enqueue({
          key: `patch:${kind}:${id}`, // later edits to this row overlay the server's answer
          what: `the new ${noun}`,
          request: () => ({ method: "POST", path: `/${segment}`, body: { ...body, op_id: id } }),
          applied: replace(kind, id),
        });
        return id;
      },
      patch(kind, id, changes, local = changes) {
        const { id: idField, segment } = KINDS[kind];
        const what = label(kind, id);
        update((p) => mapRows(p, kind, (rows) => rows.map((r) => (r[idField] === id ? { ...r, ...local } : r))));
        const merged: Fields = { ...changes };
        enqueue({
          key: `patch:${kind}:${id}`,
          what,
          changes: merged,
          local: { ...local },
          request: (version) => ({
            method: "PATCH", path: `/${segment}/${id}`,
            body: { ...merged, base_version: version(id), op_id: crypto.randomUUID() },
          }),
          applied: replace(kind, id),
        });
      },
      remove(kind, id) {
        const { id: idField, segment } = KINDS[kind];
        const what = label(kind, id);
        const opId = crypto.randomUUID();
        if (!versions.current.has(id)) {
          // Remember the version before the row leaves the screen: the delete request needs it.
          const row = (planRef.current[KINDS[kind].list] as unknown as Row[]).find((r) => r[idField] === id);
          if (row) versions.current.set(id, row.version);
        }
        update((p) => {
          const next = mapRows(p, kind, (rows) => rows.filter((r) => r[idField] !== id));
          // The server removes a deleted row's links in the same transaction.
          return { ...next, links: next.links.filter((l) => l.criterion_id !== id && l.pain_point_id !== id) };
        });
        enqueue({
          key: `delete:${kind}:${id}`,
          what: `the removal of ${what}`,
          request: (version) => ({ method: "DELETE", path: `/${segment}/${id}?base_version=${version(id)}&op_id=${opId}` }),
        });
      },
      link(criterionId, painPointId) {
        update((p) =>
          p.links.some((l) => l.criterion_id === criterionId && l.pain_point_id === painPointId)
            ? p
            : { ...p, links: [...p.links, { criterion_id: criterionId, pain_point_id: painPointId }] },
        );
        enqueue({
          key: `link:${criterionId}:${painPointId}:${edits.current}`,
          what: "the link to a pain point",
          request: () => ({ method: "POST", path: `/criteria/${criterionId}/pain-points`, body: { op_id: crypto.randomUUID(), pain_point_id: painPointId } }),
        });
      },
      unlink(criterionId, painPointId) {
        const opId = crypto.randomUUID();
        update((p) => ({ ...p, links: p.links.filter((l) => !(l.criterion_id === criterionId && l.pain_point_id === painPointId)) }));
        enqueue({
          key: `unlink:${criterionId}:${painPointId}:${edits.current}`,
          what: "the removal of a link",
          request: () => ({ method: "DELETE", path: `/criteria/${criterionId}/pain-points/${painPointId}?op_id=${opId}` }),
        });
      },
      patchPov(changes) {
        update((p) => ({ ...p, pov: { ...p.pov, ...changes } }));
        const merged: Fields = { ...changes };
        enqueue({
          key: "patch:pov",
          what: "the plan details",
          changes: merged,
          local: { ...changes },
          // The plan's own version: saves run one at a time, so this is the latest by then.
          request: () => ({ method: "PATCH", path: "", body: { ...merged, base_version: povVersion.current, op_id: crypto.randomUUID() } }),
          applied: (p, data, overlay) => {
            const server = data as PovOwnerView | null;
            if (!server) return p;
            povVersion.current = server.version;
            return { ...p, pov: { ...server, ...overlay } };
          },
        });
      },
      setTeam(changes) {
        update((p) => ({ ...p, team: { ...p.team, ...changes } }));
        const opId = crypto.randomUUID(); // one id for every retry of this assignment
        enqueue({
          key: `team:${opId}`,
          what: "the plan's team",
          request: () => ({ method: "POST", path: "/team", body: { ...changes, op_id: opId } }),
          applied: (p, data) => (data ? { ...p, team: data as Team } : p),
        });
      },
      setAccess(stakeholderId, on) {
        update((p) => ({
          ...p,
          access: on ? [...new Set([...(p.access ?? []), stakeholderId])] : (p.access ?? []).filter((id) => id !== stakeholderId),
        }));
        const opId = crypto.randomUUID();
        const who = planRef.current.stakeholders.find((s) => s.stakeholder_id === stakeholderId)?.name ?? "this person";
        enqueue({
          key: `access:${stakeholderId}:${opId}`,
          what: on ? `the invitation for ${who}` : `removing access for ${who}`,
          request: () =>
            on
              ? { method: "POST", path: `/stakeholders/${stakeholderId}/access`, body: { op_id: opId } }
              : { method: "DELETE", path: `/stakeholders/${stakeholderId}/access?op_id=${opId}` },
        });
      },
      vote(criterionId, me, kind, value) {
        // Shown at once; the averages and the members' score follow when the plan is re-read.
        update((p) => {
          if (!p.votes) return p;
          const others = p.votes.votes.filter((v) => !(v.criterion_id === criterionId && v.stakeholder_id === me && v.kind === kind));
          const votes = value === null ? others : [...others, { criterion_id: criterionId, stakeholder_id: me, kind, value }];
          return { ...p, votes: { ...p.votes, votes } };
        });
        enqueue({
          key: `vote:${criterionId}:${kind}:${edits.current}`,
          what: "your vote",
          request: () => ({ method: "POST", path: `/criteria/${criterionId}/vote`, body: { kind, value } }),
        });
      },
      warn: (text) => setNotice(text),
    };
  });

  return { plan, pending, syncing, notice, dismiss: () => setNotice(null), editor, resync, authNeeded, needAuth, signedIn };
}
