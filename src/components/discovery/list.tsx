import Link from "next/link";
import { NoAccessCard, SignInCard, SignOutButton } from "@/components/auth/sign-in";
import { formatDate, localPart } from "@/components/pov/format";
import { BADGE, LINK, MUTED } from "@/components/pov/layout";
import { GuestMark } from "@/components/pov/guest-views";
import { ListFrame } from "@/components/pov/list-view";
import { CELL, HEADER_ROW, ROW } from "@/components/renewals/layout";
import { getAccountBook } from "@/lib/accounts-api";
import { AuthRequiredError, NotAuthorizedError } from "@/lib/auth";
import { getSessions } from "@/lib/discovery-api";
import { getMySessions } from "@/lib/guest-api";
import { getPovList } from "@/lib/pov-api";
import type { MySession, SessionListItem } from "@/types/discovery";
import { STATUS_LABEL } from "./labels";
import { NewSessionForm, type LinkOption } from "./new-session-form";

const COLUMNS = [
  { label: "Session", align: "text-left" },
  { label: "With", width: 240, align: "text-left" },
  { label: "Status", width: 100, align: "text-left" },
  { label: "Facilitator", width: 140, align: "text-left" },
  { label: "Participants", width: 100, align: "text-right" },
  { label: "Use cases", width: 90, align: "text-right" },
  { label: "Updated", width: 120, align: "text-right" },
];

// Async server component: uncached API fetches, so it must render inside <Suspense>.
export async function DiscoveryList() {
  let sessions: SessionListItem[];
  let options: LinkOption[];
  try {
    // What a session can be linked to: customer accounts, and the prospects of existing PoVs.
    // Either list may be unavailable; the other still works.
    const [list, book, povs] = await Promise.all([getSessions(), getAccountBook().catch(() => null), getPovList().catch(() => [])]);
    sessions = list;
    options = [
      ...(book?.accounts ?? []).map((a) => ({ kind: "account" as const, id: a.account_id, company: a.account_name, label: a.account_name })),
      ...povs.map((p) => ({ kind: "pov" as const, id: p.pov_id, company: p.prospect_name, label: `${p.prospect_name} (${p.title})` })),
    ];
  } catch (error) {
    if (error instanceof AuthRequiredError) return <SignInCard expired={error.expired} />;
    if (!(error instanceof NotAuthorizedError)) throw error;
    // Not Delphina staff: someone from a customer sees the sessions they take part in.
    let mine: MySession[];
    try {
      mine = await getMySessions();
    } catch (again) {
      if (again instanceof AuthRequiredError) return <SignInCard expired={again.expired} />;
      if (again instanceof NotAuthorizedError) return <NoAccessCard />;
      throw again;
    }
    return <MySessions sessions={mine} />;
  }
  return (
    <>
      <header className={HEADER_ROW}>
        <h1 className="text-[15px] leading-7 font-semibold tracking-tight text-zinc-900 dark:text-zinc-50">Discovery</h1>
        <NewSessionForm options={options} />
      </header>
      <ListFrame columns={COLUMNS}>
        {sessions.length === 0 ? (
          <tr className={ROW}>
            <td colSpan={COLUMNS.length} className={`${CELL} ${MUTED}`}>
              No discovery sessions yet. Give one a title and choose who it is with, above.
            </td>
          </tr>
        ) : null}
        {sessions.map((s) => (
          <tr key={s.session_id} className={ROW}>
            <td className={`${CELL} truncate`}>
              <Link href={`/discovery/${s.session_id}`} className={`font-medium ${LINK}`}>
                {s.title}
              </Link>
              {s.status === "done" ? (
                <Link href={`/discovery/${s.session_id}/review`} className={`ml-3 text-xs ${LINK}`}>
                  Review
                </Link>
              ) : null}
            </td>
            <td className={`${CELL} truncate`}>
              {s.company_name}
              <span className={`ml-2 text-xs ${MUTED}`}>{s.pov_id ? "prospect" : "customer"}</span>
            </td>
            <td className={CELL}>
              <span className={`${BADGE} border-zinc-200 text-zinc-700 dark:border-zinc-700 dark:text-zinc-300`}>{STATUS_LABEL[s.status]}</span>
            </td>
            <td className={`${CELL} truncate`}>{localPart(s.facilitator_email)}</td>
            <td className={`${CELL} text-right tabular-nums`}>{s.participant_count}</td>
            <td className={`${CELL} text-right tabular-nums`}>{s.use_case_count}</td>
            <td className={`${CELL} text-right tabular-nums`}>{formatDate(s.updated_at)}</td>
          </tr>
        ))}
      </ListFrame>
      <div className="flex h-4 items-center justify-end">
        <SignOutButton variant="link" />
      </div>
    </>
  );
}

const MINE = [
  { label: "Session", align: "text-left" },
  { label: "Status", width: 120, align: "text-left" },
];

/** A participant's own list: the sessions they are invited to, each opening its room. */
function MySessions({ sessions }: { sessions: MySession[] }) {
  return (
    <>
      <GuestMark />
      <header className={HEADER_ROW}>
        <h1 className="text-[15px] leading-7 font-semibold tracking-tight text-zinc-900 dark:text-zinc-50">Your discovery sessions</h1>
      </header>
      <ListFrame columns={MINE}>
        {sessions.length === 0 ? (
          <tr className={ROW}>
            <td colSpan={MINE.length} className={`${CELL} ${MUTED}`}>
              No discovery session is open to you right now. Your Delphina contact will send you a link when one is.
            </td>
          </tr>
        ) : null}
        {sessions.map((s) => (
          <tr key={s.session_id} className={ROW}>
            <td className={`${CELL} truncate`}>
              <Link href={s.status === "done" ? `/discovery/${s.session_id}/review` : `/discovery/${s.session_id}/run`} className={`font-medium ${LINK}`}>
                {s.title}
              </Link>
            </td>
            <td className={CELL}>
              <span className={`${BADGE} border-zinc-200 text-zinc-700 dark:border-zinc-700 dark:text-zinc-300`}>{STATUS_LABEL[s.status]}</span>
            </td>
          </tr>
        ))}
      </ListFrame>
      <div className="flex h-4 items-center justify-end">
        <SignOutButton variant="link" />
      </div>
    </>
  );
}
