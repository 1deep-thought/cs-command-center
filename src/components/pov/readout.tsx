import Link from "next/link";
import type { ReactNode } from "react";
import { NoAccessCard, SignInCard } from "@/components/auth/sign-in";
import { AuthRequiredError, NotAuthorizedError } from "@/lib/auth";
import { getPlan, getReadoutSummary } from "@/lib/pov-api";
import type { ReadoutSummary } from "@/types/pov";
import type { PlanView } from "@/types/pov-items";
import { DASH, formatDate, formatInvestment, formatNumber, formatRange, planScore, suggestedDecision } from "./format";
import { DECISION_LABEL, EVIDENCE_LABEL, MILESTONE_LABEL, ROLE_LABEL } from "./labels";
import { CARD, LINK, MUTED } from "./layout";
import { ExecutiveSummary, PrintButton } from "./readout-client";

// The readout: one page that says how the Proof of Value went, made to be printed or saved as
// a PDF and handed to the prospect. Everything on it comes from the plan as recorded; only the
// short summary at the top is written up (see readout-client.tsx), and it says so.
// It names people but shows no email addresses.

const H2 = "text-sm font-semibold tracking-tight text-zinc-900 dark:text-zinc-50";
const TABLE = "w-full border-collapse text-[13px]";
const TH = "border-b border-zinc-300 px-2 py-1.5 text-left text-[11px] font-medium text-zinc-500 dark:border-zinc-700 dark:text-zinc-400";
const TD = "border-b border-zinc-100 px-2 py-1.5 align-top dark:border-zinc-800";
const OUTCOME: Record<number, string> = { 100: "Met", 50: "Partly met", 0: "Not met" };

function Card({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className={CARD} role="alert">
      <p className="text-[13px] font-medium text-zinc-900 dark:text-zinc-100">{title}</p>
      <p className={`mt-1 text-xs ${MUTED}`}>{children}</p>
    </div>
  );
}

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className={`text-[11px] ${MUTED}`}>{label}</dt>
      <dd className="text-[15px] font-medium text-zinc-900 tabular-nums dark:text-zinc-50">{children}</dd>
    </div>
  );
}

function Part({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="flex break-inside-avoid flex-col gap-2">
      <h2 className={H2}>{title}</h2>
      {children}
    </section>
  );
}

// Async server component: reads the route param and an uncached API fetch, so it must render
// inside <Suspense>.
export async function PovReadout({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  let plan: PlanView | null;
  try {
    plan = await getPlan(id);
  } catch (error) {
    if (error instanceof AuthRequiredError) return <SignInCard expired={error.expired} />;
    if (error instanceof NotAuthorizedError) return <NoAccessCard />;
    throw error;
  }
  if (plan === null) {
    return (
      <Card title="No such PoV">
        It may have been removed, or the link is wrong.{" "}
        <Link href="/pov" className={LINK}>
          All PoV plans
        </Link>
      </Card>
    );
  }
  const { pov, criteria, pain_points, links, milestones, stakeholders, investment, votes } = plan;
  if (pov.status !== "locked" && pov.status !== "decided") {
    return (
      <Card title="No readout yet">
        A readout is written once the plan is locked.{" "}
        <Link href={`/pov/${pov.pov_id}`} className={LINK}>
          Back to the plan
        </Link>
      </Card>
    );
  }

  // The plain summary comes with the page; the AI version is written only when someone asks.
  let summary: ReadoutSummary | null = null;
  try {
    summary = await getReadoutSummary(pov.pov_id);
  } catch {
    summary = null; // the rest of the readout does not depend on it
  }

  const decided = pov.status === "decided";
  const { score, missing } = planScore(criteria);
  const pointsTo =
    !decided && score !== null && pov.go_threshold !== null && pov.no_go_threshold !== null
      ? suggestedDecision(score, pov.go_threshold, pov.no_go_threshold)
      : null;
  const due = (kind: string) => milestones.find((m) => m.kind === kind)?.due_date ?? null;
  const kickoff = due("kickoff") ?? pov.start_date;
  const decisionBy = due("decision") ?? pov.end_date;
  const byCriterion = new Map((votes?.by_criterion ?? []).map((v) => [v.criterion_id, v]));
  const showMembers = (votes?.by_criterion ?? []).some((v) => v.outcome_count > 0);
  const valued = pain_points.filter((p) => p.value_low_minor !== null && p.value_high_minor !== null);
  const totalLow = valued.reduce((t, p) => t + (p.value_low_minor ?? 0), 0);
  const totalHigh = valued.reduce((t, p) => t + (p.value_high_minor ?? 0), 0);
  const people = stakeholders.filter((s) => s.is_active);

  return (
    <>
      <div className="flex items-center justify-between gap-3 print:hidden">
        <Link href={`/pov/${pov.pov_id}`} className={`text-xs ${LINK}`}>
          Back to the plan
        </Link>
        <PrintButton />
      </div>

      <header className="flex flex-col gap-1 border-b border-zinc-300 pb-4 dark:border-zinc-700">
        <p className={`text-xs font-medium tracking-wide uppercase ${MUTED}`}>
          {decided ? "Proof of Value readout" : "Proof of Value readout · interim, decision not yet recorded"}
        </p>
        <h1 className="text-2xl font-semibold tracking-tight text-zinc-900 dark:text-zinc-50">{pov.title}</h1>
        <p className="text-sm text-zinc-600 dark:text-zinc-300">
          {pov.prospect_name} with Delphina · {formatDate(kickoff)} to {formatDate(decisionBy)}
        </p>
      </header>

      <dl className="grid grid-cols-2 gap-x-6 gap-y-3 sm:grid-cols-4">
        <Fact label="Decision">{decided && pov.decision ? DECISION_LABEL[pov.decision] : "Not recorded yet"}</Fact>
        <Fact label="Recorded score">{score === null ? `${DASH} (${missing} without a result)` : `${score} of 100`}</Fact>
        <Fact label="Agreed thresholds">
          Go at {pov.go_threshold ?? DASH}+ · No-go below {pov.no_go_threshold ?? DASH}
        </Fact>
        <Fact label={votes && votes.members_score !== null ? `${pov.prospect_name}'s own score` : "Score points to"}>
          {votes && votes.members_score !== null ? `${votes.members_score} of 100` : pointsTo ? DECISION_LABEL[pointsTo] : DASH}
        </Fact>
      </dl>

      <Part title="Summary">
        <ExecutiveSummary povId={pov.pov_id} initial={summary} canWrite={plan.readiness.is_owner} />
      </Part>

      <Part title="Success criteria">
        <table className={TABLE}>
          <thead>
            <tr>
              <th scope="col" className={TH}>Criterion</th>
              <th scope="col" className={TH}>Target</th>
              <th scope="col" className={`${TH} text-right`}>Weight</th>
              <th scope="col" className={TH}>Result</th>
              <th scope="col" className={TH}>Outcome</th>
              {showMembers ? <th scope="col" className={TH}>Members say</th> : null}
            </tr>
          </thead>
          <tbody>
            {criteria.map((c) => {
              const solves = links
                .filter((l) => l.criterion_id === c.criterion_id)
                .map((l) => pain_points.find((p) => p.pain_point_id === l.pain_point_id)?.title)
                .filter((t) => typeof t === "string");
              const member = byCriterion.get(c.criterion_id);
              return (
                <tr key={c.criterion_id} className="break-inside-avoid">
                  <td className={TD}>
                    <span className="block font-medium text-zinc-900 dark:text-zinc-100">{c.statement}</span>
                    {solves.length > 0 ? <span className={`block text-xs ${MUTED}`}>Solves {solves.join(", ")}</span> : null}
                    {c.measurement_ref || c.evidence_source ? (
                      <span className={`block text-xs break-words ${MUTED}`}>
                        Proof: {[c.evidence_source ? EVIDENCE_LABEL[c.evidence_source] : null, c.measurement_ref].filter(Boolean).join(" · ")}
                      </span>
                    ) : null}
                  </td>
                  <td className={`${TD} tabular-nums`}>
                    {c.is_yes_no ? "Yes" : c.target_value === null ? DASH : `${formatNumber(c.target_value)} ${c.unit ?? ""}`}
                  </td>
                  <td className={`${TD} text-right tabular-nums`}>{c.weight_pct}%</td>
                  <td className={`${TD} tabular-nums`}>
                    {c.result_value === null ? DASH : c.is_yes_no ? (c.result_value ? "Yes" : "No") : `${formatNumber(c.result_value)} ${c.unit ?? ""}`}
                  </td>
                  <td className={`${TD} font-medium`}>{c.score === null ? "No result yet" : (OUTCOME[c.score] ?? `Partly met (${c.score})`)}</td>
                  {showMembers ? (
                    <td className={`${TD} tabular-nums`}>
                      {member && member.outcome_mean !== null ? `${member.outcome_mean} of 100 (${member.outcome_count} voted)` : DASH}
                    </td>
                  ) : null}
                </tr>
              );
            })}
          </tbody>
        </table>
        <p className={`text-xs ${MUTED}`}>
          The score is each criterion&apos;s weight times its outcome (met 100, partly met 50, not met 0).
          {showMembers ? ` "Members say" is the average of ${pov.prospect_name}'s own team's votes on the outcome.` : ""}
        </p>
      </Part>

      <Part title="The problems this set out to solve">
        <table className={TABLE}>
          <thead>
            <tr>
              <th scope="col" className={TH}>Pain point</th>
              <th scope="col" className={`${TH} text-right`}>Value per year</th>
              <th scope="col" className={TH}>Basis</th>
            </tr>
          </thead>
          <tbody>
            {pain_points.map((p) => (
              <tr key={p.pain_point_id} className="break-inside-avoid">
                <td className={TD}>
                  <span className="block font-medium text-zinc-900 dark:text-zinc-100">{p.title}</span>
                  {p.description ? <span className={`block text-xs ${MUTED}`}>{p.description}</span> : null}
                </td>
                <td className={`${TD} text-right tabular-nums`}>{formatRange(p.value_low_minor, p.value_high_minor, pov.currency)}</td>
                <td className={`${TD} text-xs`}>
                  {p.value_basis ?? DASH}
                  {p.value_low_minor !== null ? ` (${p.value_source === "verified" ? "verified by Delphina" : "customer estimate"})` : ""}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {valued.length > 0 ? (
          <p className="text-[13px] tabular-nums">
            Together: {formatRange(totalLow, totalHigh, pov.currency)} a year
            {valued.length < pain_points.length ? ` (${pain_points.length - valued.length} not valued)` : ""}.
            {investment ? ` Delphina invested about ${formatInvestment(investment.total_minor)} of its team's time in this Proof of Value, at no charge.` : ""}
          </p>
        ) : null}
      </Part>

      <div className="grid break-inside-avoid grid-cols-1 gap-6 sm:grid-cols-2">
        <Part title="Timeline">
          <ul className="flex flex-col gap-1 text-[13px]">
            {milestones.map((m) => (
              <li key={m.milestone_id} className="flex justify-between gap-3 tabular-nums">
                <span>{MILESTONE_LABEL[m.kind]}</span>
                <span className={MUTED}>
                  {formatDate(m.due_date)}
                  {m.completed_at ? " · done" : ""}
                </span>
              </li>
            ))}
          </ul>
        </Part>
        <Part title="Who took part">
          <ul className="flex flex-col gap-1 text-[13px]">
            {people.map((s) => (
              <li key={s.stakeholder_id} className="flex justify-between gap-3">
                <span>
                  {s.name}
                  {s.job_title ? <span className={MUTED}>, {s.job_title}</span> : null}
                </span>
                <span className={MUTED}>{s.roles.map((r) => ROLE_LABEL[r] ?? r).join(", ")}</span>
              </li>
            ))}
          </ul>
        </Part>
      </div>
    </>
  );
}
