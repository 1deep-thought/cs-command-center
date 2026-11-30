"use client";

import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import { BAD, INPUT, PRIMARY } from "@/components/pov/layout";
import type { SessionCreate, SessionView } from "@/types/discovery";

/** Something a session can be linked to: a customer account, or the prospect of an existing PoV. */
export type LinkOption = { kind: "account" | "pov"; id: string; company: string; label: string };

export function NewSessionForm({ options }: { options: LinkOption[] }) {
  const router = useRouter();
  const [title, setTitle] = useState("");
  const [choice, setChoice] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // One id per attempt: pressing the button again after a dropped connection returns the
  // session already made instead of a second one.
  const [opId, setOpId] = useState<string | null>(null);
  const accounts = options.filter((o) => o.kind === "account");
  const povs = options.filter((o) => o.kind === "pov");
  const picked = options.find((o) => `${o.kind}:${o.id}` === choice);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (busy || !title.trim() || !picked) return;
    const id = opId ?? crypto.randomUUID();
    setOpId(id);
    setBusy(true);
    setError(null);
    const body: SessionCreate =
      picked.kind === "account"
        ? { op_id: id, title: title.trim(), account_id: picked.id, company_name: picked.company }
        : { op_id: id, title: title.trim(), pov_id: picked.id };
    try {
      const res = await fetch("/api/discovery", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
      if (res.status === 201) {
        const session = (await res.json()) as SessionView;
        router.push(`/discovery/${session.session_id}`);
        return; // stay busy until the session page takes over
      }
      if (res.status === 401) setError("Your session expired. Reload the page to sign in again.");
      else if (res.status === 422) setError("Check the title (120 characters at most) and who the session is with.");
      else setError("Couldn't create the session. Try again; retrying is safe.");
    } catch {
      setError("Couldn't reach the server. Try again; retrying is safe.");
    }
    setBusy(false);
  }

  return (
    <form onSubmit={submit} className="ml-auto flex flex-wrap items-center gap-2">
      {error ? (
        <p role="alert" className={`text-xs ${BAD}`}>
          {error}
        </p>
      ) : null}
      <input
        aria-label="Session title"
        placeholder="Session title"
        maxLength={120}
        value={title}
        onChange={(e) => {
          setTitle(e.target.value);
          setOpId(null);
        }}
        className={`${INPUT} w-56`}
      />
      <select
        aria-label="Who the session is with"
        value={choice}
        onChange={(e) => {
          setChoice(e.target.value);
          setOpId(null);
        }}
        className={`${INPUT} w-64`}
      >
        <option value="">Customer or prospect…</option>
        {accounts.length > 0 ? (
          <optgroup label="Customers">
            {accounts.map((o) => (
              <option key={o.id} value={`account:${o.id}`}>
                {o.label}
              </option>
            ))}
          </optgroup>
        ) : null}
        {povs.length > 0 ? (
          <optgroup label="Prospects (from PoV plans)">
            {povs.map((o) => (
              <option key={o.id} value={`pov:${o.id}`}>
                {o.label}
              </option>
            ))}
          </optgroup>
        ) : null}
      </select>
      <button type="submit" disabled={busy || !title.trim() || !picked} className={PRIMARY}>
        {busy ? "Creating…" : "New session"}
      </button>
    </form>
  );
}
