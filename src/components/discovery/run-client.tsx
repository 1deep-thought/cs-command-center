"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { SignOutButton } from "@/components/auth/sign-in";
import { GuestMark } from "@/components/pov/guest-views";
import { BAD, BADGE, BUTTON, GOOD, INPUT, LINK, MUTED, PRIMARY, SECTIONS, STICKY_HEAD, WARN } from "@/components/pov/layout";
import { HEADER_ROW } from "@/components/renewals/layout";
import { STEPS, type LiveNote, type LiveView, type RunControl, type StepKey } from "@/types/discovery";
import { HAT_BANNER, HAT_DOT, HAT_EDGE, STATUS_LABEL } from "./labels";
import { quadrantOf } from "./outcome";

// The room of a discovery session, the same screen for everyone in it. Delphina staff also get
// the hat controls. The screen asks the server for the session every few seconds; that is how
// a hat change or someone else's point arrives (within a few seconds, not instantly).

const POLL_MS = 3000;
const stepOf = (key: StepKey | null) => STEPS.find((s) => s.key === key) ?? null;

type Draft = {
  note_id: string;
  step: StepKey;
  body: string;
  state: "saving" | "failed";
  why?: string;
  /** When the server said it had the point. From then on it should show up in a check. */
  acceptedAt?: number;
};

const REFUSED: Record<string, string> = {
  not_running: "The session isn't running, so this wasn't added.",
  wrong_step: "The hat changed before this was added.",
  full: "This session has reached its limit of points.",
};

function clock(seconds: number): string {
  const s = Math.abs(Math.trunc(seconds));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

export function RunClient({ initial }: { initial: LiveView }) {
  const id = initial.session_id;
  const [live, setLive] = useState(initial);
  const [drafts, setDrafts] = useState<Draft[]>([]);
  const [text, setText] = useState("");
  const [notice, setNotice] = useState<string | null>(null);
  const [lost, setLost] = useState(false); // the last check didn't get through
  const [gone, setGone] = useState(false); // no longer has a place in this session
  const [busy, setBusy] = useState(false); // a hat control is on its way
  const [now, setNow] = useState(() => Date.parse(initial.server_time));
  // Server clock minus this screen's clock. Set when the page arrives, corrected by every check.
  const offset = useRef<number | null>(null);
  const refreshing = useRef(false);
  const again = useRef(false); // a check was asked for while one was under way
  const [expired, setExpired] = useState(false); // the sign-in ran out

  const refresh = useCallback(async () => {
    if (refreshing.current) {
      again.current = true; // that one may predate what just happened: check once more after it
      return;
    }
    refreshing.current = true;
    do {
      again.current = false;
      const asked = Date.now();
      try {
        const res = await fetch(`/api/guest/discovery/${id}/live`, { cache: "no-store" });
        if (res.ok) {
          const next = (await res.json()) as LiveView;
          offset.current = Date.parse(next.server_time) - Date.now();
          setLive(next);
          setDrafts((list) =>
            list
              // A point of ours that the server now has is no longer a draft.
              .filter((d) => !next.notes.some((n) => n.note_id === d.note_id))
              // One the server accepted before this check began, yet is not there: it did not
              // stay (the session ended at that moment, or it was removed). Say so.
              .map((d) =>
                d.state === "saving" && d.acceptedAt !== undefined && d.acceptedAt < asked
                  ? { ...d, state: "failed" as const, why: "This point is no longer on the board." }
                  : d,
              ),
          );
          setLost(false);
        } else if (res.status === 401) {
          setExpired(true);
        } else if (res.status === 404 || res.status === 403) {
          setGone(true);
        } else {
          setLost(true);
        }
      } catch {
        setLost(true);
      }
    } while (again.current);
    refreshing.current = false;
  }, [id]);

  // Keep current: about one check every few seconds, each starting after the last one finished.
  useEffect(() => {
    if (gone || expired) return;
    let timer: ReturnType<typeof setTimeout>;
    let stopped = false;
    const tick = async () => {
      const began = Date.now();
      if (!document.hidden) await refresh();
      // A slow check eats into the wait, so the screen is never much more than POLL_MS behind.
      if (!stopped) timer = setTimeout(tick, Math.max(750, POLL_MS - (Date.now() - began)));
    };
    timer = setTimeout(tick, POLL_MS);
    return () => {
      stopped = true;
      clearTimeout(timer);
    };
  }, [refresh, gone, expired]);

  // The countdown, on the server's clock.
  useEffect(() => {
    if (offset.current === null) offset.current = Date.parse(initial.server_time) - Date.now();
    const t = setInterval(() => setNow(Date.now() + (offset.current ?? 0)), 1000);
    return () => clearInterval(t);
  }, [initial.server_time]);

  const step = stepOf(live.step);
  const running = live.status === "running" && step !== null;
  const index = step ? STEPS.findIndex((s) => s.key === step.key) : -1;
  const left = running && live.step_started_at ? (live.minutes[step.key] ?? step.minutes) * 60 - (now - Date.parse(live.step_started_at)) / 1000 : null;

  async function send(draft: Draft) {
    try {
      const res = await fetch(`/api/guest/discovery/${id}/notes`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ note_id: draft.note_id, step: draft.step, body: draft.body }),
      });
      if (res.status === 201) {
        // It stays "saving" until a check shows it on the board.
        setDrafts((list) => list.map((d) => (d.note_id === draft.note_id ? { ...d, acceptedAt: Date.now() } : d)));
        return void refresh();
      }
      const data = (await res.json().catch(() => null)) as { detail?: unknown } | null;
      const why =
        res.status === 409 && typeof data?.detail === "string"
          ? (REFUSED[data.detail] ?? "This wasn't added.")
          : res.status === 404
            ? "You no longer have a place in this session."
            : res.status === 401
              ? "Your sign-in expired. Reload the page and sign in again."
              : "This couldn't be saved.";
      setDrafts((list) => list.map((d) => (d.note_id === draft.note_id ? { ...d, state: "failed", why } : d)));
    } catch {
      setDrafts((list) => list.map((d) => (d.note_id === draft.note_id ? { ...d, state: "failed", why: "The server couldn't be reached." } : d)));
    }
  }

  function add(event: FormEvent) {
    event.preventDefault();
    const body = text.trim();
    if (!body || !running) return;
    const draft: Draft = { note_id: crypto.randomUUID(), step: step.key, body, state: "saving" };
    setDrafts((list) => [...list, draft]);
    setText("");
    void send(draft);
  }

  function retry(draft: Draft) {
    if (!running) return;
    // Under the hat everyone is on now; the same id, so it can never be added twice.
    const resent: Draft = { ...draft, step: step.key, state: "saving", why: undefined, acceptedAt: undefined };
    setDrafts((list) => list.map((d) => (d.note_id === draft.note_id ? resent : d)));
    void send(resent);
  }

  async function remove(note: LiveNote) {
    setLive((l) => ({ ...l, notes: l.notes.filter((n) => n.note_id !== note.note_id) }));
    try {
      const res = await fetch(`/api/guest/discovery/${id}/notes/${note.note_id}`, { method: "DELETE" });
      if (!res.ok) setNotice("That point couldn't be removed.");
    } catch {
      setNotice("The server couldn't be reached, so that point wasn't removed.");
    }
    void refresh();
  }

  async function press(action: RunControl["action"], to?: StepKey) {
    if (busy) return;
    setBusy(true);
    setNotice(null);
    let version = live.version;
    try {
      for (let attempt = 1; attempt <= 2; attempt += 1) {
        const body: RunControl = { base_version: version, op_id: crypto.randomUUID(), action, ...(to ? { step: to } : {}) };
        const res = await fetch(`/api/discovery/${id}/run`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
        if (res.status === 409 && attempt === 1) {
          // Something about the session changed since this screen last looked. If it is still
          // on the same hat (a colleague rated a use case, say), the press still means what it
          // meant: send it again against the session as it is now.
          const now = await fetch(`/api/guest/discovery/${id}/live`, { cache: "no-store" });
          const fresh = now.ok ? ((await now.json()) as LiveView) : null;
          if (fresh && fresh.status === live.status && fresh.step === live.step) {
            version = fresh.version;
            continue;
          }
          setNotice("Someone else moved the session at the same moment. This is where it is now.");
        } else if (res.status === 409) {
          setNotice("Someone else moved the session at the same moment. This is where it is now.");
        } else if (res.status === 401) {
          setNotice("Your sign-in expired. Reload the page and sign in again.");
        } else if (!res.ok) {
          setNotice("That didn't go through. This is where the session is now.");
        }
        break;
      }
    } catch {
      setNotice("The server couldn't be reached, so nothing changed.");
    }
    await refresh();
    setBusy(false);
  }

  const control = live.me.can_control;
  const next = index >= 0 && index < STEPS.length - 1 ? STEPS[index + 1] : null;
  const previous = index > 0 ? STEPS[index - 1] : null;
  // The hat everyone is on first, then the earlier ones, most recent first.
  const order = running ? [step, ...STEPS.slice(0, index).reverse(), ...STEPS.slice(index + 1)] : [...STEPS];
  const count = live.notes.length;

  return (
    <>
      {control ? null : <GuestMark />}
      <div className={STICKY_HEAD}>
        <header className={HEADER_ROW}>
          <div className="flex min-w-0 items-center gap-2.5">
            <Link href={control ? `/discovery/${id}` : "/discovery"} className={`text-xs ${LINK}`}>
              {control ? "Prepare" : "Your sessions"}
            </Link>
            <h1 className="max-w-[40ch] truncate text-[15px] leading-7 font-semibold tracking-tight text-zinc-900 dark:text-zinc-50" title={live.title}>
              {live.title}
            </h1>
            <span className={`truncate text-xs ${MUTED}`}>{live.company_name} with Delphina</span>
            <span className={`${BADGE} border-zinc-200 text-zinc-700 dark:border-zinc-700 dark:text-zinc-300`}>{STATUS_LABEL[live.status]}</span>
          </div>
          <Link href={`/discovery/${id}/review`} className={`ml-auto ${BUTTON} inline-flex items-center`}>
            Matrix and review
          </Link>
          <span className={`text-xs ${lost ? WARN : MUTED}`} aria-live="polite">
            {lost ? "Connection lost. Trying again…" : `You are ${live.me.name}. Updates arrive every few seconds.`}
          </span>
        </header>
        {notice || gone || expired ? (
          <p role="alert" className={`mt-1.5 flex items-center justify-end gap-2 text-xs ${BAD}`}>
            {expired
              ? "Your sign-in has run out, so this page has stopped updating. Reload it and sign in again; nothing is lost."
              : gone
                ? "You no longer have a place in this session. Ask the facilitator if that's a mistake."
                : notice}
            {gone || expired ? null : (
              <button type="button" onClick={() => setNotice(null)} className={BUTTON}>
                Dismiss
              </button>
            )}
          </p>
        ) : null}
      </div>

      {live.framing_question ? <p className="text-[15px] leading-6 text-zinc-800 dark:text-zinc-200">{live.framing_question}</p> : null}

      {running ? (
        <section aria-live="polite" className={`flex flex-col gap-2 rounded-lg border-2 p-4 ${HAT_BANNER[step.hat]}`}>
          <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1">
            <h2 className="text-2xl font-semibold tracking-tight text-zinc-900 dark:text-zinc-50">{step.label}</h2>
            <span className={`text-xs ${MUTED}`}>
              Step {index + 1} of {STEPS.length}
            </span>
            {left !== null ? (
              <span className={`ml-auto text-xl font-semibold tabular-nums ${left < 0 ? WARN : "text-zinc-900 dark:text-zinc-50"}`}>
                {left < 0 ? `Time's up · ${clock(left)} over` : `${clock(left)} left`}
              </span>
            ) : null}
          </div>
          <p className="text-[15px] leading-6 text-zinc-800 dark:text-zinc-200">{step.prompt}</p>
        </section>
      ) : (
        <section className="rounded-lg border border-zinc-200 p-4 dark:border-zinc-800">
          <h2 className="text-lg font-semibold tracking-tight text-zinc-900 dark:text-zinc-50">
            {live.status === "planned" ? "The session hasn't started yet" : "The session has ended"}
          </h2>
          <p className={`mt-1 text-[13px] ${MUTED}`}>
            {live.status === "planned"
              ? control
                ? "Start it when everyone is in the room. Everyone's screen follows within a few seconds."
                : `${live.facilitator_name} from Delphina will start it. This page follows on its own; there is nothing to reload.`
              : `${count} ${count === 1 ? "point was" : "points were"} captured. The outcome is on the “Matrix and review” page.`}
          </p>
        </section>
      )}

      <ol aria-label="The steps of the session" className="flex flex-wrap gap-1.5 text-xs">
        {STEPS.map((s, i) => (
          <li
            key={s.key}
            aria-current={running && s.key === step.key ? "step" : undefined}
            className={`flex items-center gap-1.5 rounded-md border px-2 py-1 ${
              running && s.key === step.key
                ? "border-zinc-900 font-semibold text-zinc-900 dark:border-zinc-100 dark:text-zinc-50"
                : `border-zinc-200 dark:border-zinc-800 ${running && i < index ? MUTED : "text-zinc-700 dark:text-zinc-300"}`
            }`}
          >
            <span aria-hidden="true" className={`h-2.5 w-2.5 rounded-full ${HAT_DOT[s.hat]}`} />
            {s.label}
            <span className={`tabular-nums ${MUTED}`}>{live.minutes[s.key] ?? s.minutes}m</span>
          </li>
        ))}
      </ol>

      {control ? (
        <div className="flex flex-wrap items-center gap-2" role="group" aria-label="Facilitator controls">
          {live.status === "planned" ? (
            <button type="button" onClick={() => press("start")} disabled={busy} className={PRIMARY}>
              Start the session
            </button>
          ) : null}
          {running && previous ? (
            <button type="button" onClick={() => press("goto", previous.key)} disabled={busy} className={BUTTON}>
              Back to {previous.label}
            </button>
          ) : null}
          {running && next ? (
            <button type="button" onClick={() => press("goto", next.key)} disabled={busy} className={PRIMARY}>
              Next: {next.label}
            </button>
          ) : null}
          {running ? (
            <button type="button" onClick={() => press("end")} disabled={busy} className={next ? BUTTON : PRIMARY}>
              End the session
            </button>
          ) : null}
          {live.status === "done" ? (
            <button type="button" onClick={() => press("reopen")} disabled={busy} className={BUTTON}>
              Carry on with the session
            </button>
          ) : null}
          <span className={`text-xs ${MUTED}`}>
            {busy ? "Moving everyone…" : "These move the session for everyone in the room. Anyone at Delphina can use them."}
          </span>
        </div>
      ) : null}

      {running ? (
        <form onSubmit={add} className="flex items-center gap-2">
          <input
            aria-label={`Add a point under ${step.label}`}
            placeholder={`Add your point under ${step.label}, then press Enter`}
            maxLength={500}
            value={text}
            onChange={(e) => setText(e.target.value)}
            className={`${INPUT} min-w-0 flex-1`}
            autoComplete="off"
          />
          <button type="submit" disabled={!text.trim()} className={PRIMARY}>
            Add point
          </button>
        </form>
      ) : null}

      <div className={SECTIONS}>
        {order.map((s) => {
          const notes = live.notes.filter((n) => n.step === s.key);
          const mine = drafts.filter((d) => d.step === s.key);
          const current = running && s.key === step.key;
          if (notes.length === 0 && mine.length === 0 && !current) return null;
          return (
            <section key={s.key} className="flex flex-col gap-1.5">
              <h3 className="flex items-center gap-2 text-[13px] font-semibold text-zinc-900 dark:text-zinc-100">
                <span aria-hidden="true" className={`h-3 w-3 rounded-full ${HAT_DOT[s.hat]}`} />
                {s.label}
                <span className={`font-normal tabular-nums ${MUTED}`}>{notes.length}</span>
              </h3>
              {notes.length === 0 && mine.length === 0 ? <p className={`text-xs ${MUTED}`}>No points yet under this hat.</p> : null}
              <ul className="flex flex-col gap-1">
                {notes.map((n) => (
                  <li key={n.note_id} className={`group/row flex items-start gap-3 rounded-md border border-l-4 border-zinc-200 px-3 py-1.5 dark:border-zinc-800 ${HAT_EDGE[s.hat]}`}>
                    <span className="min-w-0 flex-1 text-[13px] break-words text-zinc-900 dark:text-zinc-100">{n.body}</span>
                    {quadrantOf(live.ratings[n.note_id]) ? (
                      <span className={`${BADGE} shrink-0 border-zinc-200 text-zinc-700 dark:border-zinc-700 dark:text-zinc-300`}>{quadrantOf(live.ratings[n.note_id])?.name}</span>
                    ) : null}
                    <span className={`shrink-0 text-xs ${MUTED}`}>
                      {n.mine ? "You" : n.author_name}
                      {n.author_kind === "delphina" ? " · Delphina" : ""}
                    </span>
                    {n.mine || control ? (
                      <button type="button" onClick={() => remove(n)} aria-label={`Remove the point “${n.body.slice(0, 60)}”`} className={`shrink-0 text-xs ${LINK}`}>
                        Remove
                      </button>
                    ) : null}
                  </li>
                ))}
                {mine.map((d) => (
                  <li key={d.note_id} className={`flex items-start gap-3 rounded-md border border-l-4 border-dashed border-zinc-300 px-3 py-1.5 dark:border-zinc-700 ${HAT_EDGE[s.hat]}`}>
                    <span className="min-w-0 flex-1 text-[13px] break-words text-zinc-900 dark:text-zinc-100">{d.body}</span>
                    {d.state === "saving" ? (
                      <span className={`shrink-0 text-xs ${MUTED}`}>Saving…</span>
                    ) : (
                      <span className={`flex shrink-0 items-center gap-2 text-xs ${BAD}`} role="alert">
                        {d.why}
                        {running ? (
                          <button type="button" onClick={() => retry(d)} className={BUTTON}>
                            Add under {step.label}
                          </button>
                        ) : null}
                        <button type="button" onClick={() => setDrafts((list) => list.filter((x) => x.note_id !== d.note_id))} className={BUTTON}>
                          Discard
                        </button>
                      </span>
                    )}
                  </li>
                ))}
              </ul>
            </section>
          );
        })}
      </div>

      <div className="flex h-5 items-center justify-between gap-3">
        <p className={`min-w-0 truncate text-[11px] leading-4 ${MUTED}`}>
          In the room: {live.facilitator_name} (facilitator){live.participant_names.length > 0 ? `, ${live.participant_names.join(", ")}` : ""}
          <span className={count > 0 ? ` ${GOOD}` : ""}> · {count} {count === 1 ? "point" : "points"}</span>
        </p>
        <SignOutButton variant="link" />
      </div>
    </>
  );
}
