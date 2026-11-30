"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { SignOutButton } from "@/components/auth/sign-in";
import { EditText, Remove } from "@/components/pov/controls";
import { localPart } from "@/components/pov/format";
import { BAD, BADGE, BUTTON, GOOD, INPUT, LINK, MUTED, POV_TABLE, SECTIONS, SECTION_HEAD, SECTION_TITLE, STICKY_HEAD, TH, WARN } from "@/components/pov/layout";
import { CELL, HEADER_ROW, ROW, TABLE_FRAME } from "@/components/renewals/layout";
import { MAX_PARTICIPANTS, SESSION_MINUTES, STEPS, type Participant, type SessionPatch, type SessionView, type StepKey } from "@/types/discovery";
import type { StaffMember } from "@/types/pov";
import { HAT_DOT, STATUS_LABEL } from "./labels";

// Preparing a discovery session: who it is with, the question it will answer, who takes part
// and how the 30 minutes are split. A change shows at once and saves in the background, one
// save at a time (each carries the version it was made against).

type Changes = Omit<SessionPatch, "base_version" | "op_id">;
const EMAIL = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;
const REFUSED: Record<string, string> = {
  participant_is_staff: "That email belongs to someone at Delphina. Delphina people don't need to be added: they can already open every session.",
  facilitator_not_staff: "The facilitator has to be someone at Delphina who can sign in.",
  cannot_check_staff: "That email couldn't be checked just now. Try again in a moment.",
};

type Queued = { changes: Changes; opId: string };

function useSession(initial: SessionView) {
  const [session, setSession] = useState(initial);
  const [pending, setPending] = useState(0);
  const [notice, setNotice] = useState<string | null>(null);
  const version = useRef(initial.version);
  const saved = useRef(initial); // what the server last confirmed
  const queue = useRef<Queued[]>([]);
  const running = useRef(false);
  const url = `/api/discovery/${initial.session_id}`;

  /** Show what is saved: re-read it, or fall back to the last version the server confirmed. */
  const reload = useCallback(async () => {
    try {
      const res = await fetch(url, { cache: "no-store" });
      if (res.ok) saved.current = (await res.json()) as SessionView;
    } catch {
      // Offline: the last confirmed version is the best we have.
    }
    version.current = saved.current.version;
    setSession(saved.current);
  }, [url]);

  const run = useCallback(async () => {
    if (running.current) return;
    running.current = true;
    while (queue.current.length > 0) {
      const { changes, opId } = queue.current[0];
      let failure: string | null = null;
      // The same op id on the second try: if the first one did land, the server says so
      // instead of applying it twice or calling it a conflict.
      for (let attempt = 1; attempt <= 2; attempt += 1) {
        failure = null;
        let retry = false;
        try {
          const res = await fetch(url, {
            method: "PATCH",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ ...changes, base_version: version.current, op_id: opId }),
          });
          const data = (await res.json().catch(() => null)) as Record<string, unknown> | null;
          if (res.ok && data) {
            saved.current = data as unknown as SessionView;
            version.current = saved.current.version;
          } else if (res.status === 409) {
            failure = "Someone else changed this session at the same time, so your change wasn't saved. Their version is shown now.";
          } else if (res.status === 422) {
            failure = (typeof data?.detail === "string" && REFUSED[data.detail]) || "That value isn't allowed, so it wasn't saved.";
          } else if (res.status === 401) {
            failure = "Your sign-in expired, so the change wasn't saved. Reload the page and sign in again.";
          } else if (res.status === 404) {
            failure = "This session no longer exists.";
          } else {
            failure = "The change couldn't be saved. What is shown now is what is saved.";
            retry = res.status >= 500;
          }
        } catch {
          failure = "The server couldn't be reached, so the change wasn't saved. What is shown now is what is saved.";
          retry = true;
        }
        if (!retry) break;
        if (attempt === 1) await new Promise((resolve) => setTimeout(resolve, 1500));
      }
      if (failure === null) {
        queue.current.shift();
      } else {
        const dropped = queue.current.length - 1;
        queue.current = [];
        setNotice(failure + (dropped > 0 ? ` ${dropped} later ${dropped === 1 ? "change was" : "changes were"} not saved either.` : ""));
        await reload(); // never leave something on screen that was not saved
      }
      setPending(queue.current.length);
    }
    running.current = false;
  }, [reload, url]);

  const save = useCallback(
    (changes: Changes) => {
      setSession((s) => ({ ...s, ...changes }) as SessionView);
      queue.current.push({ changes, opId: crypto.randomUUID() });
      setPending(queue.current.length);
      void run();
    },
    [run],
  );

  // Leaving with unsaved changes: the browser asks first.
  useEffect(() => {
    if (pending === 0) return;
    const guard = (event: BeforeUnloadEvent) => event.preventDefault();
    window.addEventListener("beforeunload", guard);
    return () => window.removeEventListener("beforeunload", guard);
  }, [pending]);

  return { session, save, pending, notice, dismiss: () => setNotice(null), version };
}

/** "2026-12-03T17:00:00+00:00" → the value a datetime-local input wants, in this browser's time zone. */
function toLocalInput(iso: string | null): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${String(d.getFullYear()).padStart(4, "0")}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

/** The planned date and time. Typed freely and saved when the field is left, not on every keystroke. */
function WhenInput({ value, onCommit }: { value: string | null; onCommit: (iso: string | null) => void }) {
  const savedText = toLocalInput(value);
  const [draft, setDraft] = useState(savedText);
  const [seen, setSeen] = useState(savedText);
  if (seen !== savedText) {
    // The saved value changed underneath (our own save, or a colleague's): show it.
    setSeen(savedText);
    setDraft(savedText);
  }
  return (
    <input
      type="datetime-local"
      aria-label="When the session is planned"
      value={draft}
      onChange={(e) => setDraft(e.target.value)}
      onBlur={() => {
        if (draft === savedText) return;
        const d = draft ? new Date(draft) : null;
        if (d && (Number.isNaN(d.getTime()) || d.getFullYear() < 2000 || d.getFullYear() > 2100)) return setDraft(savedText);
        onCommit(d ? d.toISOString() : null);
      }}
      className={`${INPUT} w-56`}
    />
  );
}

export function SessionPrepare({ session: initial, invited }: { session: SessionView; invited: Participant[] }) {
  const router = useRouter();
  const { session, save, pending, notice, dismiss, version } = useSession(initial);
  const [staff, setStaff] = useState<StaffMember[] | null>(null);
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const [confirmRemove, setConfirmRemove] = useState(false);
  const [removing, setRemoving] = useState(false);

  useEffect(() => {
    let live = true;
    fetch("/api/pov/staff", { cache: "no-store" })
      .then((res) => (res.ok ? (res.json() as Promise<StaffMember[]>) : null))
      .then((list) => live && setStaff(list))
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, []);

  const people = session.participants;
  const full = people.length >= MAX_PARTICIPANTS;
  const total = STEPS.reduce((t, step) => t + (session.minutes[step.key] ?? 0), 0);
  const notYetAdded = invited.filter((p) => !people.some((x) => x.email === p.email));

  function add(event: FormEvent) {
    event.preventDefault();
    const person = { name: name.trim(), email: email.trim().toLowerCase() };
    if (!person.name || !person.email) return setProblem("Give a name and an email address.");
    if (!EMAIL.test(person.email)) return setProblem(`“${person.email}” doesn't look like an email address.`);
    if (people.some((p) => p.email === person.email)) return setProblem("That person is already on the list.");
    if (full) return setProblem(`A session has at most ${MAX_PARTICIPANTS} participants.`);
    setProblem(null);
    setName("");
    setEmail("");
    save({ participants: [...people, person] });
  }

  function setMinutes(key: StepKey, text: string): boolean | void {
    const n = Number(text);
    if (!Number.isInteger(n) || n < 1 || n > 20) {
      setProblem("A step takes a whole number of minutes, from 1 to 20.");
      return false;
    }
    setProblem(null);
    if (n === session.minutes[key]) return false; // "05" over a saved 5: nothing to save
    save({ minutes: { ...session.minutes, [key]: n } });
  }

  async function remove() {
    if (removing || pending > 0) return;
    setRemoving(true);
    try {
      const res = await fetch(`/api/discovery/${session.session_id}?base_version=${version.current}&op_id=${crypto.randomUUID()}`, { method: "DELETE" });
      if (res.status === 204) {
        router.push("/discovery");
        return;
      }
      setProblem(res.status === 409 ? "The session changed just now. Reload the page, then remove it." : "The session couldn't be removed. Try again.");
    } catch {
      setProblem("The server couldn't be reached, so the session wasn't removed.");
    }
    setRemoving(false);
    setConfirmRemove(false);
  }

  const facilitators = staff ?? [];
  const facilitatorListed = facilitators.some((s) => s.email === session.facilitator_email);

  return (
    <>
      <div className={STICKY_HEAD}>
        <header className={HEADER_ROW}>
          <div className="flex min-w-0 items-center gap-2.5">
            <Link href="/discovery" className={`text-xs ${LINK}`}>
              Discovery
            </Link>
            <h1 className="max-w-[40ch] truncate text-[15px] leading-7 font-semibold tracking-tight text-zinc-900 dark:text-zinc-50" title={session.title}>
              {session.title}
            </h1>
            {session.pov_id ? (
              <Link href={`/pov/${session.pov_id}`} className={`truncate text-xs ${LINK}`}>
                Prospect: {session.company_name}
              </Link>
            ) : (
              <a href={`/#/account/${session.account_id}`} className={`truncate text-xs ${LINK}`}>
                Customer: {session.company_name}
              </a>
            )}
            <span className={`${BADGE} border-zinc-200 text-zinc-700 dark:border-zinc-700 dark:text-zinc-300`}>{STATUS_LABEL[session.status]}</span>
          </div>
          <Link href={`/discovery/${session.session_id}/run`} className={`ml-auto ${BUTTON} inline-flex items-center`}>
            Open the session room
          </Link>
          {session.status === "planned" ? null : (
            <Link href={`/discovery/${session.session_id}/review`} className={`${BUTTON} inline-flex items-center`}>
              Matrix and review
            </Link>
          )}
          <span className={`text-xs ${pending > 0 ? MUTED : GOOD}`} aria-live="polite">
            {pending > 0 ? `Saving ${pending === 1 ? "a change" : `${pending} changes`}…` : "All changes saved"}
          </span>
        </header>
        {notice || problem ? (
          <p role="alert" className={`mt-1.5 flex items-center justify-end gap-2 text-xs ${BAD}`}>
            {notice ?? problem}
            <button
              type="button"
              onClick={() => {
                dismiss();
                setProblem(null);
              }}
              className={BUTTON}
            >
              Dismiss
            </button>
          </p>
        ) : null}
      </div>

      <div className={SECTIONS}>
        <section className="flex flex-col gap-1.5">
          <div className={SECTION_HEAD}>
            <h2 className={SECTION_TITLE}>The session</h2>
          </div>
          <div className="grid grid-cols-[150px_1fr] items-center gap-x-3 gap-y-1.5 text-[13px]">
            <span className={MUTED}>Title</span>
            <EditText value={session.title} onCommit={(title) => save({ title })} editable label="Session title" required maxLength={120} />
            <span className={MUTED}>Question to answer</span>
            <EditText
              value={session.framing_question ?? ""}
              onCommit={(v) => save({ framing_question: v || null })}
              editable
              label="The question this session will answer"
              placeholder="For example: where would faster reporting change the most for your team?"
              maxLength={300}
            />
            <span className={MUTED}>Facilitator</span>
            <select
              aria-label="Facilitator"
              value={session.facilitator_email}
              disabled={staff === null}
              onChange={(e) => save({ facilitator_email: e.target.value })}
              className={`${INPUT} w-64`}
            >
              {facilitatorListed ? null : <option value={session.facilitator_email}>{localPart(session.facilitator_email)}</option>}
              {facilitators.map((s) => (
                <option key={s.email} value={s.email}>
                  {localPart(s.email)}
                </option>
              ))}
            </select>
            <span className={MUTED}>When</span>
            <span className="flex items-center gap-2">
              <WhenInput value={session.scheduled_at} onCommit={(scheduled_at) => save({ scheduled_at })} />
              <span className={`text-xs ${MUTED}`}>Optional, in your own time zone</span>
            </span>
          </div>
        </section>

        <section className="flex flex-col gap-1.5">
          <div className={SECTION_HEAD}>
            <h2 className={SECTION_TITLE}>Participants from {session.company_name}</h2>
            <span className={`ml-auto text-xs tabular-nums ${MUTED}`}>
              {people.length} of {MAX_PARTICIPANTS}
            </span>
          </div>
          <div className={`${TABLE_FRAME} overflow-x-auto`}>
            <table className={POV_TABLE}>
              <thead>
                <tr>
                  <th scope="col" className={TH}>
                    Name
                  </th>
                  <th scope="col" className={TH}>
                    Email they sign in with
                  </th>
                  <th scope="col" className={TH} style={{ width: 44 }}>
                    <span className="sr-only">Remove</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {people.length === 0 ? (
                  <tr className={ROW}>
                    <td colSpan={3} className={`${CELL} ${MUTED}`}>
                      Nobody yet. Add the people from {session.company_name} who will take part.
                    </td>
                  </tr>
                ) : null}
                {people.map((p) => (
                  <tr key={p.email} className={`group/row ${ROW}`}>
                    <td className={`${CELL} font-medium`}>{p.name}</td>
                    <td className={CELL}>{p.email}</td>
                    <td className="pr-2 text-right">
                      <Remove onRemove={() => save({ participants: people.filter((x) => x.email !== p.email) })} label={p.name} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <form onSubmit={add} className="flex flex-wrap items-center gap-2">
            <input aria-label="Participant's name" placeholder="Name" maxLength={120} value={name} onChange={(e) => setName(e.target.value)} disabled={full} className={`${INPUT} w-56`} />
            <input aria-label="Participant's email" placeholder="Email" type="email" maxLength={254} value={email} onChange={(e) => setEmail(e.target.value)} disabled={full} className={`${INPUT} w-64`} />
            <button type="submit" disabled={full} className={BUTTON}>
              Add participant
            </button>
            {notYetAdded.length > 0 && !full ? (
              <button
                type="button"
                onClick={() => save({ participants: [...people, ...notYetAdded].slice(0, MAX_PARTICIPANTS) })}
                className={BUTTON}
                title={notYetAdded.map((p) => p.name).join(", ")}
              >
                Add the {notYetAdded.length === 1 ? "person" : `${notYetAdded.length} people`} invited to this PoV
              </button>
            ) : null}
          </form>
          <p className={`text-xs ${MUTED}`}>
            Participants sign in with Google using this email, then open the session room. Send them its link:
            the address of the page behind &quot;Open the session room&quot;. Delphina people don&apos;t need adding.
          </p>
        </section>

        <section className="flex flex-col gap-1.5">
          <div className={SECTION_HEAD}>
            <h2 className={SECTION_TITLE}>The {SESSION_MINUTES} minutes</h2>
            <span className={`ml-auto text-xs tabular-nums ${total === SESSION_MINUTES ? GOOD : WARN}`}>
              {total} minutes{total === SESSION_MINUTES ? "" : `, ${Math.abs(total - SESSION_MINUTES)} ${total > SESSION_MINUTES ? "over" : "under"} ${SESSION_MINUTES}`}
            </span>
          </div>
          <div className={`${TABLE_FRAME} overflow-x-auto`}>
            <table className={POV_TABLE}>
              <thead>
                <tr>
                  <th scope="col" className={TH} style={{ width: 260 }}>
                    Step
                  </th>
                  <th scope="col" className={TH}>
                    What the group is asked
                  </th>
                  <th scope="col" className={`${TH} text-right`} style={{ width: 90 }}>
                    Minutes
                  </th>
                </tr>
              </thead>
              <tbody>
                {STEPS.map((step) => (
                  <tr key={step.key} className={ROW}>
                    <td className={`${CELL} font-medium`}>
                      <span className="flex items-center gap-2">
                        <span aria-hidden="true" className={`h-3 w-3 shrink-0 rounded-full ${HAT_DOT[step.hat]}`} />
                        {step.label}
                      </span>
                    </td>
                    <td className={`${CELL} ${MUTED}`}>{step.prompt}</td>
                    <td className={`${CELL} text-right tabular-nums`}>
                      <EditText
                        value={String(session.minutes[step.key] ?? step.minutes)}
                        onCommit={(v) => setMinutes(step.key, v)}
                        editable
                        label={`Minutes for ${step.label}`}
                        required
                        className="text-right tabular-nums"
                      />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      </div>

      <div className="flex h-7 items-center justify-between gap-3">
        <span className="flex items-center gap-2 text-xs">
          {confirmRemove ? (
            <>
              <span className={BAD}>Remove this session for everyone?</span>
              <button type="button" onClick={remove} disabled={removing || pending > 0} className={BUTTON}>
                {removing ? "Removing…" : "Yes, remove it"}
              </button>
              <button type="button" onClick={() => setConfirmRemove(false)} className={BUTTON}>
                Keep it
              </button>
            </>
          ) : (
            <button type="button" onClick={() => setConfirmRemove(true)} className={`${LINK} text-xs`}>
              Remove this session
            </button>
          )}
        </span>
        <SignOutButton variant="link" />
      </div>
    </>
  );
}
