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
