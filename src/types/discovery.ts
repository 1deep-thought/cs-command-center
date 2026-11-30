// Mirrors api/_lib/discovery.py. Change both together.
//
// A discovery session is a 30-minute Six Thinking Hats brainstorm with a customer or prospect.
// It belongs to exactly one customer account or one PoV's prospect. Anyone at Delphina can see
// and change a session; the customer's people who take part are listed on it by email.

export type SessionStatus = "planned" | "running" | "done";
export type Hat = "none" | "blue" | "white" | "green" | "red" | "yellow" | "black";
export type StepKey = "intro" | "blue_open" | "white" | "green" | "red" | "yellow" | "black" | "blue_close";

/** The steps of a session, in order, with their default minutes (30 in all). */
export const STEPS: readonly { key: StepKey; hat: Hat; label: string; minutes: number; prompt: string }[] = [
  { key: "intro", hat: "none", label: "Introductions and rules", minutes: 3, prompt: "Who is here, and how the hats work: one hat at a time, everyone wears the same one." },
  { key: "blue_open", hat: "blue", label: "Blue hat: the goal", minutes: 2, prompt: "What is this session for, and what would a good outcome look like?" },
  { key: "white", hat: "white", label: "White hat: facts", minutes: 5, prompt: "What do we know today? Systems, data, numbers, who does what. No opinions." },
  { key: "green", hat: "green", label: "Green hat: ideas", minutes: 7, prompt: "What could we do? Quantity over quality; nothing is judged yet." },
  { key: "red", hat: "red", label: "Red hat: gut feel", minutes: 2, prompt: "How do these ideas feel? Quick reactions, no need to justify." },
  { key: "yellow", hat: "yellow", label: "Yellow hat: benefits", minutes: 4, prompt: "Why would each idea be worth doing?" },
  { key: "black", hat: "black", label: "Black hat: risks", minutes: 4, prompt: "What could make each idea hard, or go wrong?" },
  { key: "blue_close", hat: "blue", label: "Blue hat: wrap-up", minutes: 3, prompt: "Looking at the whole picture: what do we take forward, and who owns it?" },
];
export const SESSION_MINUTES = 30;
export const MAX_PARTICIPANTS = 10;

/** Someone from the customer's side who takes part. */
export interface Participant {
  email: string;
  name: string;
}

export interface SessionListItem {
  session_id: string;
  title: string;
  company_name: string;
  account_id: string | null;
  pov_id: string | null;
  status: SessionStatus;
  facilitator_email: string;
  scheduled_at: string | null;
  held_at: string | null;
  participant_count: number;
  note_count: number;
  use_case_count: number;
  updated_at: string;
}

export interface SessionView {
  session_id: string;
  title: string;
  company_name: string;
  account_id: string | null;
  pov_id: string | null;
  framing_question: string | null;
  status: SessionStatus;
  facilitator_email: string;
  scheduled_at: string | null;
  held_at: string | null;
  participants: Participant[];
  minutes: Record<StepKey, number>;
  note_count: number;
  use_case_count: number;
  version: number;
  created_by: string;
  created_at: string;
  updated_by: string;
  updated_at: string;
}

/** POST /api/py/discovery. Link to a customer account (account_id + company_name) or to a PoV
 * (pov_id; the company is that PoV's prospect). 422 "pov_not_found". */
export interface SessionCreate {
  op_id?: string;
  title: string;
  account_id?: string;
  company_name?: string;
  pov_id?: string;
  framing_question?: string;
}

/** PATCH /api/py/discovery/{id}. Only the fields sent change. 409 {code:"version_conflict",
 * current}; 422 "participant_is_staff" | "facilitator_not_staff" | "cannot_check_staff". */
export interface SessionPatch {
  base_version: number;
  op_id: string;
  title?: string;
  framing_question?: string | null;
  facilitator_email?: string;
  scheduled_at?: string | null;
  participants?: Participant[];
  minutes?: Record<StepKey, number>;
}

// ---- the live run (mirrors api/_lib/discovery_live.py)
//
// Everyone in the room (Delphina staff and the session's participants) re-reads LiveView every
// few seconds from /api/guest/discovery/{id}/live. It carries no email addresses.

/** One row of a participant's own list (GET /api/guest/discovery). */
export interface MySession {
  session_id: string;
  title: string;
  company_name: string;
  status: SessionStatus;
  scheduled_at: string | null;
}

export interface LiveNote {
  note_id: string;
  step: StepKey;
  body: string;
  author_name: string;
  author_kind: "delphina" | "participant";
  /** This person wrote it, so they may remove it. */
  mine: boolean;
  created_at: string;
}

export type Level = "low" | "high";

/** Where a use case sits on the 2x2. Either side may still be unrated. */
export interface Rating {
  value: Level | null;
  effort: Level | null;
}

export interface Chosen {
  note_id: string;
  /** A name as typed, never an email address. */
  owner: string | null;
  next_step: string | null;
}

/** POST /api/discovery/{id}/ideas/{note_id}/rating (Delphina staff). Replaces that use case's
 * rating; both null clears it. 422 "not_an_idea" | "not_started"; 409 "busy". */
export interface RatingIn {
  op_id: string;
  value: Level | null;
  effort: Level | null;
}

/** POST /api/discovery/{id}/ideas/{note_id}/choice (Delphina staff). 422 "not_an_idea" |
 * "not_started" | "too_many"; 409 "busy". */
export interface ChoiceIn {
  op_id: string;
  chosen: boolean;
  owner?: string | null;
  next_step?: string | null;
}

/** The step whose points are the session's use cases. */
export const IDEA_STEP: StepKey = "green";

export interface LiveView {
  session_id: string;
  title: string;
  company_name: string;
  framing_question: string | null;
  status: SessionStatus;
  /** The step everyone is on, while the session is running. */
  step: StepKey | null;
  step_started_at: string | null;
  minutes: Record<StepKey, number>;
  version: number;
  facilitator_name: string;
  participant_names: string[];
  notes: LiveNote[];
  held_at: string | null;
  /** The outcome: each use case's place on the 2x2, keyed by its note_id. Use cases are the
   * points written under the Green hat. */
  ratings: Record<string, Rating>;
  /** The use cases the group decided to take forward, in the order they were chosen. */
  chosen: Chosen[];
  /** The server's clock, for the countdown (screens' own clocks differ). */
  server_time: string;
  me: { name: string; kind: "delphina" | "participant"; can_control: boolean };
}

/** POST /api/guest/discovery/{id}/notes. 409 "not_running" | "wrong_step" | "full". A point goes
 * under the step everyone is on (or the one just before it). */
export interface NoteIn {
  note_id: string;
  step: StepKey;
  body: string;
}

/** POST /api/discovery/{id}/run (Delphina staff). 409 "version_conflict"; 422 "already_started" |
 * "not_running" | "not_finished". */
export interface RunControl {
  base_version: number;
  op_id: string;
  action: "start" | "goto" | "end" | "reopen";
  step?: StepKey;
}
