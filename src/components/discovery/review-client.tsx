"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { EditText } from "@/components/pov/controls";
import { formatDate } from "@/components/pov/format";
import { GuestMark } from "@/components/pov/guest-views";
import { BAD, BUTTON, LINK, MUTED } from "@/components/pov/layout";
import { PrintButton } from "@/components/pov/readout-client";
import { IDEA_STEP, STEPS, type ChoiceIn, type Chosen, type LiveView, type Rating, type RatingIn } from "@/types/discovery";
import { HAT_DOT, HAT_EDGE } from "./labels";
import { LevelToggle, Matrix, quadrantOf } from "./outcome";

// The outcome of a discovery session, on one page made to be printed or shared: the 2x2, the
// use cases taken forward, and every point by hat. Everyone in the session can read it;
// Delphina staff also place the use cases and record what is taken forward.

const H2 = "text-sm font-semibold tracking-tight text-zinc-900 dark:text-zinc-50";
const TH = "border-b border-zinc-300 px-2 py-1.5 text-left text-[11px] font-medium text-zinc-500 dark:border-zinc-700 dark:text-zinc-400";
const TD = "border-b border-zinc-100 px-2 py-1.5 align-top dark:border-zinc-800";
const REFUSED: Record<string, string> = {
  not_an_idea: "That point is no longer on the board.",
  not_started: "The session hasn't started yet.",
  too_many: "At most 10 use cases can be taken forward.",
  busy: "Several people were saving at once. Try that again.",
};

export function ReviewClient({ initial }: { initial: LiveView }) {
  const id = initial.session_id;
  const [live, setLive] = useState(initial);
  const [notice, setNotice] = useState<string | null>(null);
  const [saving, setSaving] = useState(0);
  const chain = useRef<Promise<void>>(Promise.resolve()); // one save at a time, in order
  const waiting = useRef(0); // saves not finished yet
  const edits = useRef(0); // goes up with every change made here
  const failed = useRef(false); // a save was refused: re-read once the rest have finished

  const refresh = useCallback(async () => {
    const at = edits.current;
    try {
      const res = await fetch(`/api/guest/discovery/${id}/live`, { cache: "no-store" });
      // A read that began before the latest change here would undo it on screen: drop it.
      if (res.ok && at === edits.current && waiting.current === 0) setLive((await res.json()) as LiveView);
    } catch {
      // Keep what is shown; the next action or reload will catch up.
    }
  }, [id]);

  // While the session is still running, follow it.
  const running = live.status === "running";
  useEffect(() => {
    if (!running) return;
    const t = setInterval(() => {
      if (!document.hidden && waiting.current === 0) void refresh();
    }, 5000);
    return () => clearInterval(t);
  }, [running, refresh]);

  /** Show the change at once, save it, and fall back to what the server has if it is refused. */
  function save(path: string, body: RatingIn | ChoiceIn, optimistic: (l: LiveView) => LiveView) {
    edits.current += 1;
    waiting.current += 1;
    setLive(optimistic);
    setSaving(waiting.current);
    chain.current = chain.current.then(async () => {
      let failure: string | null = null;
      try {
        const res = await fetch(`/api/discovery/${id}/ideas/${path}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
        if (!res.ok) {
          const data = (await res.json().catch(() => null)) as { detail?: unknown } | null;
          failure =
            res.status === 401
              ? "Your sign-in expired, so that wasn't saved. Reload the page and sign in again."
              : ((typeof data?.detail === "string" && REFUSED[data.detail]) || "That couldn't be saved. What is shown now is what is saved.");
        }
      } catch {
        failure = "The server couldn't be reached, so that wasn't saved.";
      }
      if (failure) {
        setNotice(failure);
        failed.current = true;
      }
      waiting.current -= 1;
      setSaving(waiting.current);
      if (waiting.current === 0 && failed.current) {
        failed.current = false;
        await refresh(); // never leave something on screen that was not saved
      }
    });
  }

  const rate = (noteId: string, rating: Rating) =>
    save(`${noteId}/rating`, { op_id: crypto.randomUUID(), ...rating }, (l) => {
      const ratings = { ...l.ratings };
      if (rating.value || rating.effort) ratings[noteId] = rating;
      else delete ratings[noteId];
      return { ...l, ratings };
    });

  const choose = (noteId: string, next: Chosen | null) =>
    save(
      `${noteId}/choice`,
      next ? { op_id: crypto.randomUUID(), chosen: true, owner: next.owner, next_step: next.next_step } : { op_id: crypto.randomUUID(), chosen: false },
      (l) => {
        const at = l.chosen.findIndex((c) => c.note_id === noteId);
        const chosen = next === null ? l.chosen.filter((c) => c.note_id !== noteId) : at < 0 ? [...l.chosen, next] : l.chosen.map((c) => (c.note_id === noteId ? next : c));
        return { ...l, chosen };
      },
    );

  const staff = live.me.can_control;
  const ideas = live.notes.filter((n) => n.step === IDEA_STEP);
  const chosen = live.chosen.filter((c) => ideas.some((i) => i.note_id === c.note_id));
  const text = (noteId: string) => ideas.find((i) => i.note_id === noteId)?.body ?? "";
  const started = live.status !== "planned";

  return (
    <>
      {staff ? null : <GuestMark />}
      <div className="flex items-center justify-between gap-3 print:hidden">
        <span className="flex items-center gap-3 text-xs">
          <Link href={`/discovery/${id}/run`} className={LINK}>
            Back to the session room
          </Link>
          {staff ? (
            <Link href={`/discovery/${id}`} className={LINK}>
              Prepare
            </Link>
          ) : null}
        </span>
        <span className="flex items-center gap-3">
          {staff ? <span className={`text-xs ${MUTED}`} aria-live="polite">{saving > 0 ? "Saving…" : "All changes saved"}</span> : null}
          <PrintButton />
        </span>
      </div>
      {notice ? (
        <p role="alert" className={`flex items-center justify-end gap-2 text-xs ${BAD} print:hidden`}>
          {notice}
          <button type="button" onClick={() => setNotice(null)} className={BUTTON}>
            Dismiss
          </button>
        </p>
      ) : null}

      <header className="flex flex-col gap-1 border-b border-zinc-300 pb-4 dark:border-zinc-700">
        <p className={`text-xs font-medium tracking-wide uppercase ${MUTED}`}>
          Discovery session{live.status === "done" ? "" : live.status === "running" ? " · in progress" : " · not started yet"}
        </p>
        <h1 className="text-2xl font-semibold tracking-tight text-zinc-900 dark:text-zinc-50">{live.title}</h1>
        <p className="text-sm text-zinc-600 dark:text-zinc-300">
          {live.company_name} with Delphina{live.held_at ? ` · ${formatDate(live.held_at)}` : ""}
        </p>
        {live.framing_question ? <p className="mt-1 text-[15px] leading-6 text-zinc-800 dark:text-zinc-200">{live.framing_question}</p> : null}
      </header>

      {!started ? (
        <p className={`text-sm ${MUTED}`}>The session hasn&apos;t started yet. Its use cases and outcome will appear here.</p>
      ) : (
        <>
          <section className="flex flex-col gap-2">
            <h2 className={H2}>Use cases by value and effort</h2>
            {ideas.length === 0 ? (
              <p className={`text-sm ${MUTED}`}>No use cases yet. They are the points added under the Green hat.</p>
            ) : (
              <Matrix ideas={ideas} ratings={live.ratings} chosen={chosen} />
            )}
          </section>

          <section className="flex break-inside-avoid flex-col gap-2">
            <h2 className={H2}>Taken forward</h2>
            {chosen.length === 0 ? (
              <p className={`text-sm ${MUTED}`}>{staff ? "Nothing chosen yet. Tick “Take forward” on a use case below." : "Nothing has been chosen yet."}</p>
            ) : (
              <table className="w-full border-collapse text-[13px]">
                <thead>
                  <tr>
                    <th scope="col" className={TH}>Use case</th>
                    <th scope="col" className={TH} style={{ width: "18%" }}>Where it sits</th>
                    <th scope="col" className={TH} style={{ width: "18%" }}>Owner</th>
                    <th scope="col" className={TH} style={{ width: "30%" }}>Next step</th>
                  </tr>
                </thead>
                <tbody>
                  {chosen.map((c) => (
                    <tr key={c.note_id} className="break-inside-avoid">
                      <td className={`${TD} font-medium text-zinc-900 dark:text-zinc-100`}>{text(c.note_id)}</td>
                      <td className={TD}>{quadrantOf(live.ratings[c.note_id])?.name ?? "Not placed yet"}</td>
                      <td className={TD}>
                        {staff ? (
                          <>
                            <span className="print:hidden">
                              <EditText value={c.owner ?? ""} onCommit={(v) => choose(c.note_id, { ...c, owner: v || null })} editable label={`Owner of ${text(c.note_id)}`} placeholder="Who owns it" maxLength={120} />
                            </span>
                            <span className="hidden break-words print:inline">{c.owner ?? ""}</span>
                          </>
                        ) : (
                          <span className="break-words">{c.owner ?? ""}</span>
                        )}
                      </td>
                      <td className={TD}>
                        {staff ? (
                          <>
                            <span className="print:hidden">
                              <EditText value={c.next_step ?? ""} onCommit={(v) => choose(c.note_id, { ...c, next_step: v || null })} editable label={`Next step for ${text(c.note_id)}`} placeholder="What happens next" maxLength={300} />
                            </span>
                            <span className="hidden break-words print:inline">{c.next_step ?? ""}</span>
                          </>
                        ) : (
                          <span className="break-words">{c.next_step ?? ""}</span>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </section>

          {staff && ideas.length > 0 ? (
            <section className="flex flex-col gap-2 print:hidden">
              <h2 className={H2}>Place the use cases</h2>
              <p className={`text-xs ${MUTED}`}>
                Set value from what the group said under the Yellow hat and effort from the Black hat. Anyone at Delphina can change these; participants see the result.
              </p>
              <ul className="flex flex-col gap-1">
                {ideas.map((idea) => {
                  const rating = live.ratings[idea.note_id] ?? { value: null, effort: null };
                  const picked = chosen.find((c) => c.note_id === idea.note_id);
                  return (
                    <li key={idea.note_id} className={`flex flex-wrap items-center gap-x-4 gap-y-1 rounded-md border border-l-4 border-zinc-200 px-3 py-1.5 dark:border-zinc-800 ${HAT_EDGE.green}`}>
                      <span className="min-w-0 flex-1 basis-64 text-[13px] text-zinc-900 dark:text-zinc-100">{idea.body}</span>
                      <LevelToggle label="Value" of={idea.body} value={rating.value} onChange={(value) => rate(idea.note_id, { ...rating, value })} />
                      <LevelToggle label="Effort" of={idea.body} value={rating.effort} onChange={(effort) => rate(idea.note_id, { ...rating, effort })} />
                      <label className="flex items-center gap-1.5 text-xs">
                        <input
                          type="checkbox"
                          checked={Boolean(picked)}
                          onChange={(e) => {
                            if (e.target.checked) return choose(idea.note_id, { note_id: idea.note_id, owner: null, next_step: null });
                            // Un-ticking drops the owner and next step with it: ask first when there is something to lose.
                            if ((picked?.owner || picked?.next_step) && !window.confirm("Drop this use case from “Taken forward”? Its owner and next step will be removed.")) return;
                            choose(idea.note_id, null);
                          }}
                        />
                        Take forward
                      </label>
                    </li>
                  );
                })}
              </ul>
            </section>
          ) : null}

          <section className="flex flex-col gap-3">
            <h2 className={H2}>Everything that was said</h2>
            {STEPS.map((s) => {
              const notes = live.notes.filter((n) => n.step === s.key);
              if (notes.length === 0) return null;
              return (
                <div key={s.key} className="flex break-inside-avoid flex-col gap-1">
                  <h3 className="flex items-center gap-2 text-[13px] font-semibold text-zinc-900 dark:text-zinc-100">
                    <span aria-hidden="true" className={`h-3 w-3 rounded-full ${HAT_DOT[s.hat]}`} />
                    {s.label}
                  </h3>
                  <ul className="flex flex-col gap-0.5">
                    {notes.map((n) => (
                      <li key={n.note_id} className="flex items-baseline justify-between gap-3 text-[13px]">
                        <span className="min-w-0 break-words text-zinc-900 dark:text-zinc-100">{n.body}</span>
                        <span className={`shrink-0 text-xs ${MUTED}`}>
                          {n.author_name}
                          {n.author_kind === "delphina" ? " · Delphina" : ""}
                        </span>
                      </li>
                    ))}
                  </ul>
                </div>
              );
            })}
          </section>

          <p className={`text-xs ${MUTED}`}>
            In the room: {live.facilitator_name} (facilitator, Delphina){live.participant_names.length > 0 ? `, ${live.participant_names.join(", ")}` : ""}.
          </p>
        </>
      )}
    </>
  );
}
