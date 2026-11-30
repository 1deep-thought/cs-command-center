"use client";

import { GOOD, MUTED, SEG, SEG_ACTIVE, SEG_WRAP } from "@/components/pov/layout";
import type { Chosen, Level, LiveNote, Rating } from "@/types/discovery";

// The outcome of a session: use cases placed on a 2x2 of effort against business value.
// Shared by the session room (where the facilitator rates as the group talks) and the review page.

export const QUADRANTS: readonly { key: string; value: Level; effort: Level; name: string; advice: string; lead: boolean }[] = [
  { key: "quick", value: "high", effort: "low", name: "Quick wins", advice: "High value, low effort. Do these first.", lead: true },
  { key: "bets", value: "high", effort: "high", name: "Big bets", advice: "High value, high effort. Plan and resource them.", lead: false },
  { key: "fill", value: "low", effort: "low", name: "Fill-ins", advice: "Low value, low effort. Only when there is spare time.", lead: false },
  { key: "park", value: "low", effort: "high", name: "Park", advice: "Low value, high effort. Leave these out.", lead: false },
];

export function quadrantOf(rating: Rating | undefined) {
  return rating?.value && rating.effort ? (QUADRANTS.find((q) => q.value === rating.value && q.effort === rating.effort) ?? null) : null;
}

/** Low / High for one side of a use case's rating. Pressing the chosen one again clears it. */
export function LevelToggle({ label, of, value, onChange }: { label: string; of: string; value: Level | null; onChange: (next: Level | null) => void }) {
  return (
    <span className="flex items-center gap-1.5 text-xs">
      <span className={MUTED}>{label}</span>
      <span className={SEG_WRAP} role="group" aria-label={`${label} of ${of}`}>
        {(["low", "high"] as const).map((level) => (
          <button
            key={level}
            type="button"
            aria-pressed={value === level}
            onClick={() => onChange(value === level ? null : level)}
            className={`${SEG} ${value === level ? SEG_ACTIVE : ""}`}
          >
            {level === "low" ? "Low" : "High"}
          </button>
        ))}
      </span>
    </span>
  );
}

/** The 2x2: business value up the side, effort along the bottom, each use case in its quadrant. */
export function Matrix({ ideas, ratings, chosen }: { ideas: LiveNote[]; ratings: Record<string, Rating>; chosen: Chosen[] }) {
  const taken = new Set(chosen.map((c) => c.note_id));
  const unplaced = ideas.filter((idea) => quadrantOf(ratings[idea.note_id]) === null);
  return (
    <div className="flex flex-col gap-2">
      <div className="grid grid-cols-[auto_1fr_1fr] gap-2" role="group" aria-label="Use cases by business value and effort">
        {(["high", "low"] as const).map((value) => (
          <div key={value} className="contents">
            <div className={`flex w-16 items-center justify-end text-xs ${MUTED}`}>
              <span>
                {value === "high" ? "High" : "Low"}
                <span className="block text-[11px]">value</span>
              </span>
            </div>
            {QUADRANTS.filter((q) => q.value === value).map((q) => {
              const here = ideas.filter((idea) => quadrantOf(ratings[idea.note_id])?.key === q.key);
              return (
                <section
                  key={q.key}
                  aria-label={`${q.name}: ${q.advice}`}
                  className={`flex min-h-32 break-inside-avoid flex-col gap-1.5 rounded-lg border p-3 ${
                    q.lead ? "border-2 border-emerald-500 bg-emerald-50 dark:bg-emerald-950/30" : "border-zinc-300 dark:border-zinc-700"
                  }`}
                >
                  <h3 className="flex items-baseline gap-2 text-[13px] font-semibold text-zinc-900 dark:text-zinc-50">
                    {q.name}
                    <span className={`text-[11px] font-normal ${MUTED}`}>{q.advice}</span>
                  </h3>
                  {here.length === 0 ? <p className={`text-xs ${MUTED}`}>Nothing here.</p> : null}
                  <ul className="flex flex-col gap-1">
                    {here.map((idea) => (
                      <li key={idea.note_id} className="rounded-md border border-zinc-200 bg-white px-2 py-1 text-[13px] text-zinc-900 dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-100">
                        {idea.body}
                        {taken.has(idea.note_id) ? (
                          <span className={`ml-2 text-xs font-medium whitespace-nowrap ${GOOD}`}>
                            <span aria-hidden="true">✓ </span>Taken forward
                          </span>
                        ) : null}
                      </li>
                    ))}
                  </ul>
                </section>
              );
            })}
          </div>
        ))}
        <div aria-hidden="true" />
        <div className={`text-center text-xs ${MUTED}`}>Low effort</div>
        <div className={`text-center text-xs ${MUTED}`}>High effort</div>
      </div>
      {unplaced.length > 0 ? (
        <p className={`text-xs ${MUTED}`}>
          Not placed yet ({unplaced.length}): {unplaced.map((idea) => idea.body).join(" · ")}
        </p>
      ) : null}
    </div>
  );
}
