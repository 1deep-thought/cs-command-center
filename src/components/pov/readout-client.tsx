"use client";

import { useState } from "react";
import type { ReadoutSummary } from "@/types/pov";
import { BAD, BUTTON, MUTED } from "./layout";

export function PrintButton() {
  return (
    <button type="button" onClick={() => window.print()} className={`${BUTTON} print:hidden`}>
      Print or save as PDF
    </button>
  );
}

/** The short summary at the top of the readout. It starts as the standard one, built from the
 * plan. Someone who may change the plan can ask for an AI-written version; the server uses the
 * model's text only if it sticks to the plan's facts, and always writes the decision itself. */
export function ExecutiveSummary({
  povId,
  initial,
  canWrite,
}: {
  povId: string;
  /** The standard summary, or null when it couldn't be read. */
  initial: ReadoutSummary | null;
  /** This person may change the plan, so they may ask for the AI version (each one costs a little). */
  canWrite: boolean;
}) {
  const [summary, setSummary] = useState(initial);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);

  async function write() {
    if (busy) return;
    setBusy(true);
    setNotice(null);
    try {
      const res = await fetch(`/api/pov/${povId}/readout-summary`, { method: "POST" });
      if (res.ok) {
        const next = (await res.json()) as ReadoutSummary;
        setSummary(next);
        if (next.source !== "ai") setNotice("The AI version couldn't be used this time, so this is the standard summary.");
      } else if (res.status === 401) {
        setNotice("Your sign-in has expired. Reload the page and sign in again.");
      } else if (res.status === 403) {
        setNotice("Only the plan's Account Executive, Solution Engineer or an admin can ask for the AI version.");
      } else {
        setNotice("The AI version couldn't be written just now.");
      }
    } catch {
      setNotice("The AI version couldn't be written just now.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex flex-col gap-1.5" aria-busy={busy}>
      {summary ? (
        <p className="text-[15px] leading-7 text-zinc-800 dark:text-zinc-200">{summary.text}</p>
      ) : (
        <p className={`text-sm ${MUTED} print:hidden`}>The summary couldn&apos;t be read just now. The rest of the readout is complete.</p>
      )}
      <p className={`flex flex-wrap items-center gap-x-3 gap-y-1 text-xs ${MUTED}`}>
        {summary ? (
          <span>
            {summary.source === "ai"
              ? "Summary written by AI from this plan's recorded facts; the decision and thresholds are stated from the record."
              : "Standard summary, built from this plan's recorded facts."}
          </span>
        ) : null}
        {summary?.source === "ai" ? <span className="print:hidden">Read it through before you share it.</span> : null}
        {canWrite ? (
          <button type="button" onClick={write} disabled={busy} className={`${BUTTON} print:hidden`}>
            {busy ? "Writing…" : summary?.source === "ai" ? "Write it again" : "Write the summary with AI"}
          </button>
        ) : null}
        {notice ? (
          <span role="alert" className={`${BAD} print:hidden`}>
            {notice}
          </span>
        ) : null}
      </p>
    </div>
  );
}
