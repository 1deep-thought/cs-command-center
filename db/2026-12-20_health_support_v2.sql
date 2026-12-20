-- Health score v2: rebuild the support pillar from core.fct_support_ticket(_event).
-- Project rosy-pivot-169701. MOCK DATA. Run after 2026-12-20_support_tickets_mock.sql.
-- Rewrites every snapshot day in cs_analytics.account_health_daily and account_health_components.
-- Rerunnable. To undo within 7 days, restore both tables with FOR SYSTEM_TIME AS OF a time
-- before the run (BigQuery time travel).
--
-- Support pillar, still 25 of 100 points (each metric scores 0 at red, 100 at green, linear between):
--   metric                      weight  green   red    value
--   open_high_priority_tickets  0.08    0       2      open urgent/high tickets at the end of the day
--   csat_30d                    0.06    4.3     3.5    mean CSAT submitted in the last 30 days (none: metric skipped)
--   sla_breaches_30d            0.04    0       3      SLA breaches in the last 30 days
--   ticket_volume_change_30d    0.03    0       0.5    (opened last 30d + 2) / (opened prior 30d + 2) - 1
--   aging_open_tickets          0.02    0       3      open tickets older than 14 days
--   reopen_rate_30d             0.02    0.05    0.2    reopens / resolutions in the last 30 days (none: skipped)
-- The +2 on both sides of the volume ratio keeps one or two tickets from swinging the metric.
--
-- Unchanged from v1: health_score = sum(score x weight) / sum(available weight) across all pillars;
-- a guardrail caps the score at 55; bands are green >= 70, yellow >= 50, red below.
-- Guardrails: support_load (3+ open urgent/high or 3+ escalated open tickets, as in v1) and the new
-- aged_escalation (an escalated urgent ticket open more than 7 days). Other guardrails are kept.
-- Risk flags high_priority_ticket and sla_breach are recomputed from the new tables; others are kept.

CREATE TEMP FUNCTION lin(v FLOAT64, green FLOAT64, red FLOAT64) AS (
  IF(v IS NULL, NULL, ROUND(100 * LEAST(1, GREATEST(0, (v - red) / (green - red))), 1)));

CREATE TEMP TABLE days AS
SELECT DISTINCT snapshot_date AS d,
  TIMESTAMP(DATE_ADD(snapshot_date, INTERVAL 1 DAY)) AS cutoff  -- end of the snapshot day, UTC
FROM `rosy-pivot-169701.cs_analytics.account_health_daily`
WHERE snapshot_date BETWEEN '2026-01-01' AND '2026-12-31';

-- Each ticket's state, priority and escalation as they stood at the end of each snapshot day.
CREATE TEMP TABLE asof AS
WITH ev AS (
  SELECT ticket_id, account_id, event_type, from_value, to_value, occurred_at
  FROM `rosy-pivot-169701.core.fct_support_ticket_event`
  WHERE occurred_at >= '2025-11-01'
    AND event_type IN ('created', 'state_changed', 'resolved', 'reopened', 'priority_changed', 'escalated')
),
first_priority AS (  -- priority before any change: the first change's from_value, else the current one
  SELECT t.ticket_id,
    COALESCE(ARRAY_AGG(e.from_value IGNORE NULLS ORDER BY e.occurred_at LIMIT 1)[SAFE_OFFSET(0)], ANY_VALUE(t.priority)) AS p0
  FROM `rosy-pivot-169701.core.fct_support_ticket` t
  LEFT JOIN ev e ON e.ticket_id = t.ticket_id AND e.event_type = 'priority_changed'
  GROUP BY 1
)
SELECT
  dy.d, t.account_id, t.ticket_id, t.created_at,
  ARRAY_AGG(IF(e.event_type IN ('created', 'state_changed', 'resolved', 'reopened'), e.to_value, NULL) IGNORE NULLS
            ORDER BY e.occurred_at DESC LIMIT 1)[SAFE_OFFSET(0)] AS state,
  COALESCE(ARRAY_AGG(IF(e.event_type = 'priority_changed', e.to_value, NULL) IGNORE NULLS
                     ORDER BY e.occurred_at DESC LIMIT 1)[SAFE_OFFSET(0)], ANY_VALUE(fp.p0)) AS priority,
  LOGICAL_OR(e.event_type = 'escalated') AS escalated
FROM days dy
JOIN `rosy-pivot-169701.core.fct_support_ticket` t ON t.created_at < dy.cutoff AND t.account_id IS NOT NULL
JOIN ev e ON e.ticket_id = t.ticket_id AND e.occurred_at < dy.cutoff
JOIN first_priority fp ON fp.ticket_id = t.ticket_id
GROUP BY 1, 2, 3, 4;

CREATE TEMP TABLE open_m AS
SELECT d, account_id,
  COUNT(*) AS open_tickets,
  COUNTIF(priority IN ('high', 'urgent')) AS open_high_priority_tickets,
  COUNTIF(escalated) AS escalated_open_tickets,
  COUNTIF(created_at < TIMESTAMP_SUB(TIMESTAMP(DATE_ADD(d, INTERVAL 1 DAY)), INTERVAL 14 DAY)) AS aging_open_tickets,
  COUNTIF(escalated AND priority = 'urgent'
          AND created_at < TIMESTAMP_SUB(TIMESTAMP(DATE_ADD(d, INTERVAL 1 DAY)), INTERVAL 7 DAY)) AS aged_escalations
FROM asof WHERE state != 'closed'
GROUP BY 1, 2;

-- Windowed metrics: last 30 days = d-29..d, prior 30 days = d-59..d-30.
CREATE TEMP TABLE win_m AS
WITH t AS (
  SELECT account_id, DATE(created_at) AS day, first_response_minutes
  FROM `rosy-pivot-169701.core.fct_support_ticket`
  WHERE created_at >= '2025-11-01' AND account_id IS NOT NULL
),
e AS (
  SELECT account_id, DATE(occurred_at) AS day, event_type, to_value
  FROM `rosy-pivot-169701.core.fct_support_ticket_event`
  WHERE occurred_at >= '2025-11-01' AND account_id IS NOT NULL
    AND event_type IN ('sla_breached', 'csat_submitted', 'reopened', 'resolved')
),
acct AS (
  SELECT DISTINCT h.snapshot_date AS d, h.account_id
  FROM `rosy-pivot-169701.cs_analytics.account_health_daily` h
  WHERE h.snapshot_date IN (SELECT d FROM days)
),
tw AS (
  SELECT a.d, a.account_id,
    COUNTIF(t.day BETWEEN DATE_SUB(a.d, INTERVAL 29 DAY) AND a.d) AS opened_30d,
    COUNTIF(t.day BETWEEN DATE_SUB(a.d, INTERVAL 59 DAY) AND DATE_SUB(a.d, INTERVAL 30 DAY)) AS opened_prior_30d,
    APPROX_QUANTILES(IF(t.day BETWEEN DATE_SUB(a.d, INTERVAL 29 DAY) AND a.d, t.first_response_minutes, NULL), 2 IGNORE NULLS)[SAFE_OFFSET(1)] AS median_fr_mins
  FROM acct a
  LEFT JOIN t ON t.account_id = a.account_id AND t.day BETWEEN DATE_SUB(a.d, INTERVAL 59 DAY) AND a.d
  GROUP BY 1, 2
),
ew AS (
  SELECT a.d, a.account_id,
    COUNTIF(e.event_type = 'sla_breached') AS sla_breaches_30d,
    AVG(IF(e.event_type = 'csat_submitted', CAST(e.to_value AS FLOAT64), NULL)) AS csat_30d,
    COUNTIF(e.event_type = 'reopened') AS reopens_30d,
    COUNTIF(e.event_type = 'resolved') AS resolves_30d
  FROM acct a
  LEFT JOIN e ON e.account_id = a.account_id AND e.day BETWEEN DATE_SUB(a.d, INTERVAL 29 DAY) AND a.d
  GROUP BY 1, 2
)
SELECT tw.*, ew.sla_breaches_30d, ew.csat_30d, ew.reopens_30d, ew.resolves_30d
FROM tw JOIN ew USING (d, account_id);

CREATE TEMP TABLE support AS
SELECT w.d, w.account_id,
  IFNULL(o.open_tickets, 0) AS open_tickets,
  IFNULL(o.open_high_priority_tickets, 0) AS ohp,
  IFNULL(o.escalated_open_tickets, 0) AS esc,
  IFNULL(o.aging_open_tickets, 0) AS aging,
  IFNULL(o.aged_escalations, 0) AS aged_esc,
  w.opened_30d, w.opened_prior_30d, w.median_fr_mins, w.sla_breaches_30d, w.csat_30d,
  (w.opened_30d + 2) / (w.opened_prior_30d + 2) - 1 AS volume_change,
  SAFE_DIVIDE(w.reopens_30d, NULLIF(w.resolves_30d, 0)) AS reopen_rate
FROM win_m w
LEFT JOIN open_m o USING (d, account_id);

CREATE TEMP TABLE support_rows AS
SELECT s.d AS snapshot_date, s.account_id, 'support' AS component, m.metric, m.metric_label, m.value,
  lin(m.value, m.green, m.red) AS score, m.weight, m.green AS green_threshold, m.red AS red_threshold, m.improve_hint
FROM support s,
UNNEST([
  STRUCT('open_high_priority_tickets' AS metric, 'Open urgent/high tickets' AS metric_label, CAST(s.ohp AS FLOAT64) AS value,
         0.08 AS weight, 0.0 AS green, 2.0 AS red, 'Get an owner and ETA on each urgent ticket and tell the customer.' AS improve_hint),
  ('csat_30d', 'CSAT (30 days)', s.csat_30d, 0.06, 4.3, 3.5, 'Read recent low CSAT responses and follow up personally.'),
  ('sla_breaches_30d', 'SLA breaches (30 days)', CAST(s.sla_breaches_30d AS FLOAT64), 0.04, 0.0, 3.0,
   'Review breached tickets with support and agree a faster path for this account.'),
  ('ticket_volume_change_30d', 'Ticket volume (last 30 days vs prior 30)', s.volume_change, 0.03, 0.0, 0.5,
   'Group the new tickets by cause and fix the top one with the customer.'),
  ('aging_open_tickets', 'Open tickets older than 14 days', CAST(s.aging AS FLOAT64), 0.02, 0.0, 3.0,
   'Close out or set a date on every ticket open more than two weeks.'),
  ('reopen_rate_30d', 'Reopened tickets (30 days)', s.reopen_rate, 0.02, 0.05, 0.2,
   'Check reopened tickets for fixes that did not hold and confirm the fix with the customer.')
]) m
WHERE m.value IS NOT NULL;

-- Components: swap the support rows, then re-spread points over the available weight.
DELETE FROM `rosy-pivot-169701.cs_analytics.account_health_components`
WHERE snapshot_date IN (SELECT d FROM days) AND component = 'support';

INSERT INTO `rosy-pivot-169701.cs_analytics.account_health_components`
  (snapshot_date, account_id, component, metric, metric_label, value, score, weight, contribution_points,
   points_available, green_threshold, red_threshold, improve_hint, _loaded_at)
SELECT snapshot_date, account_id, component, metric, metric_label, value, score, weight, NULL, NULL,
  green_threshold, red_threshold, improve_hint, CURRENT_TIMESTAMP()
FROM support_rows;

UPDATE `rosy-pivot-169701.cs_analytics.account_health_components` c
SET contribution_points = ROUND(c.score * c.weight / w.total_weight, 2),
    points_available = ROUND((100 - c.score) * c.weight / w.total_weight, 2)
FROM (SELECT snapshot_date, account_id, SUM(weight) AS total_weight
      FROM `rosy-pivot-169701.cs_analytics.account_health_components`
      WHERE snapshot_date IN (SELECT d FROM days) GROUP BY 1, 2) w
WHERE c.snapshot_date = w.snapshot_date AND c.account_id = w.account_id
  AND c.snapshot_date IN (SELECT d FROM days);

-- Daily rows: support numbers, pillar score, total, guardrails, band, flags.
UPDATE `rosy-pivot-169701.cs_analytics.account_health_daily` h
SET open_tickets = s.open_tickets,
    open_high_priority_tickets = s.ohp,
    escalated_open_tickets = s.esc,
    tickets_opened_30d = s.opened_30d,
    sla_breaches_30d = s.sla_breaches_30d,
    median_first_response_mins_30d = s.median_fr_mins,
    csat_30d = s.csat_30d,
    health_support_score = p.support_score,
    health_score_uncapped = p.total,
    health_guardrails = g.guardrails,
    health_score = IF(ARRAY_LENGTH(g.guardrails) > 0, LEAST(p.total, 55), p.total),
    health_band = CASE WHEN IF(ARRAY_LENGTH(g.guardrails) > 0, LEAST(p.total, 55), p.total) >= 70 THEN 'green'
                       WHEN IF(ARRAY_LENGTH(g.guardrails) > 0, LEAST(p.total, 55), p.total) >= 50 THEN 'yellow'
                       ELSE 'red' END,
    risk_flags = ARRAY_CONCAT(
      ARRAY(SELECT f FROM UNNEST(h.risk_flags) f WHERE f NOT IN ('high_priority_ticket', 'sla_breach', 'aged_escalation')),
      IF(s.ohp >= 1, ['high_priority_ticket'], []),
      IF(s.sla_breaches_30d >= 1, ['sla_breach'], []),
      IF(s.aged_esc >= 1, ['aged_escalation'], [])),
    health_score_version = 'v2',
    health_rules_version = 'v2'
FROM support s
JOIN (SELECT snapshot_date, account_id,
        ROUND(SUM(score * weight) / SUM(weight), 1) AS total,
        ROUND(SAFE_DIVIDE(SUM(IF(component = 'support', score * weight, 0)), SUM(IF(component = 'support', weight, 0))), 1) AS support_score
      FROM `rosy-pivot-169701.cs_analytics.account_health_components`
      WHERE snapshot_date IN (SELECT d FROM days) GROUP BY 1, 2) p
  ON p.snapshot_date = s.d AND p.account_id = s.account_id
JOIN (SELECT h2.snapshot_date, h2.account_id,
        ARRAY_CONCAT(
          ARRAY(SELECT x FROM UNNEST(h2.health_guardrails) x WHERE x NOT IN ('support_load', 'aged_escalation')),
          IF(s2.ohp >= 3 OR s2.esc >= 3, ['support_load'], []),
          IF(s2.aged_esc >= 1, ['aged_escalation'], [])) AS guardrails
      FROM `rosy-pivot-169701.cs_analytics.account_health_daily` h2
      JOIN support s2 ON s2.d = h2.snapshot_date AND s2.account_id = h2.account_id
      WHERE h2.snapshot_date IN (SELECT d FROM days)) g
  ON g.snapshot_date = s.d AND g.account_id = s.account_id
WHERE h.snapshot_date = s.d AND h.account_id = s.account_id
  AND h.snapshot_date IN (SELECT d FROM days);
