-- Mock support tickets and their lifecycle (project rosy-pivot-169701). MOCK DATA ONLY.
-- Run after 2026-12-20_support_tickets_tables.sql. Rerunnable: every run gives the same rows.
--
-- 1. Gives the 12 prospects (core.dim_account lifecycle_stage = 'opportunity') Pylon accounts,
--    trial contacts and 5 to 25 trial tickets each.
-- 2. Adds a few tickets to the accounts the health score already shows as red or yellow, so their
--    support story matches: an escalated urgent incident and a reopened bug for red accounts,
--    a little more volume and an aging bug for yellow ones.
-- 3. Rebuilds staging.stg_pylon__issue_events for every Pylon issue, ending each trail in the
--    issue's current state and timestamps.
-- 4. Rebuilds core.fct_support_ticket and core.fct_support_ticket_event from staging.
--
-- Randomness is a hash of stable ids (FARM_FINGERPRINT), so the output never changes between runs.
-- Rows this script adds to existing staging tables carry _loaded_at = marker and are deleted first.
-- All timestamps stop at the mock data's last sync, 2026-11-21. No message text, and prospect
-- contacts get role names and .example emails only.

DECLARE anchor TIMESTAMP DEFAULT TIMESTAMP '2026-11-21 23:00:00+00';  -- latest moment in the mock data
DECLARE synced TIMESTAMP DEFAULT TIMESTAMP '2026-11-21 23:30:00+00';  -- matches existing _synced_at
DECLARE marker TIMESTAMP DEFAULT TIMESTAMP '2026-12-20 00:00:00+00';  -- _loaded_at of rows added here

-- Uniform [0, 1) from a seed string, and a UUID-shaped id from a seed string.
CREATE TEMP FUNCTION rnd(seed STRING) AS (MOD(ABS(FARM_FINGERPRINT(seed)), 1000000) / 1000000.0);
CREATE TEMP FUNCTION uid(seed STRING) AS (
  FORMAT('%s-%s-4%s-8%s-%s', SUBSTR(TO_HEX(MD5(seed)), 1, 8), SUBSTR(TO_HEX(MD5(seed)), 9, 4),
         SUBSTR(TO_HEX(MD5(seed)), 14, 3), SUBSTR(TO_HEX(MD5(seed)), 18, 3), SUBSTR(TO_HEX(MD5(seed)), 21, 12)));
-- Pylon SLA targets in seconds, read off the existing mock issues' breach flags.
CREATE TEMP FUNCTION fr_target(p STRING) AS (
  CASE p WHEN 'urgent' THEN 3600 WHEN 'high' THEN 14400 WHEN 'normal' THEN 28800 ELSE 86400 END);
CREATE TEMP FUNCTION res_target(p STRING) AS (
  CASE p WHEN 'urgent' THEN 21600 WHEN 'high' THEN 86400 WHEN 'normal' THEN 172800 ELSE 518400 END);

-- 0. Remove what an earlier run added -----------------------------------------------------------
DELETE FROM `rosy-pivot-169701.staging.stg_pylon__issue_tags` WHERE _loaded_at = marker;
DELETE FROM `rosy-pivot-169701.staging.stg_pylon__survey_responses` WHERE _loaded_at = marker;
DELETE FROM `rosy-pivot-169701.staging.stg_pylon__issue_external_links` WHERE _loaded_at = marker;
DELETE FROM `rosy-pivot-169701.staging.stg_pylon__issues` WHERE _loaded_at = marker;
DELETE FROM `rosy-pivot-169701.staging.stg_pylon__contacts` WHERE _loaded_at = marker;
DELETE FROM `rosy-pivot-169701.staging.stg_pylon__account_crm_links` WHERE _loaded_at = marker;
DELETE FROM `rosy-pivot-169701.staging.stg_pylon__accounts` WHERE _loaded_at = marker;
DELETE FROM `rosy-pivot-169701.core.xwalk_account` WHERE source = 'pylon' AND _loaded_at = marker;

-- 1. Prospects get Pylon accounts and trial contacts -------------------------------------------
CREATE TEMP TABLE prospect AS
SELECT
  d.account_id, d.account_name, d.primary_domain, d.hubspot_company_id, d.segment,
  uid(CONCAT('pylon-account:', d.account_id)) AS pylon_account_id,
  REGEXP_REPLACE(LOWER(d.account_name), r'[^a-z0-9]+', '') AS slug,
  5 + CAST(FLOOR(rnd(CONCAT('n:', d.account_id)) * 21) AS INT64) AS n_tickets,       -- 5..25
  21 + CAST(FLOOR(rnd(CONCAT('trial:', d.account_id)) * 40) AS INT64) AS trial_days  -- 21..60
FROM `rosy-pivot-169701.core.dim_account` d
WHERE d.lifecycle_stage = 'opportunity' AND NOT IFNULL(d.is_deleted, FALSE);

INSERT INTO `rosy-pivot-169701.staging.stg_pylon__accounts`
  (pylon_account_id, name, type, is_disabled, primary_domain, domains, owner_user_id, parent_pylon_account_id,
   tags, latest_customer_activity_at, latest_vendor_activity_at, created_at, custom_fields, _synced_at, _loaded_at)
SELECT pylon_account_id, account_name, 'prospect', FALSE, primary_domain, [primary_domain], NULL, NULL,
  ARRAY(SELECT t FROM UNNEST([segment, 'trial']) t WHERE t IS NOT NULL), NULL, NULL,
  TIMESTAMP_SUB(anchor, INTERVAL trial_days DAY), JSON '{}', synced, marker
FROM prospect;

INSERT INTO `rosy-pivot-169701.staging.stg_pylon__account_crm_links`
  (pylon_account_id, crm_source, crm_record_id, link_origin, _loaded_at)
SELECT pylon_account_id, 'hubspot', hubspot_company_id, 'crm_settings', marker FROM prospect;

INSERT INTO `rosy-pivot-169701.core.xwalk_account`
  (source, source_account_id, account_id, match_method, match_confidence, matched_at, _loaded_at)
SELECT 'pylon', pylon_account_id, account_id, 'crm_ref', 0.95, marker, marker FROM prospect;

INSERT INTO `rosy-pivot-169701.staging.stg_pylon__contacts`
  (contact_id, name, email, emails, email_hash, pylon_account_id, portal_role, _synced_at, _loaded_at)
SELECT
  uid(CONCAT('pylon-contact:', p.account_id, ':', r.k)), CONCAT(r.title, ' (', p.account_name, ')'),
  CONCAT(r.handle, '@', p.slug, '.example'), [CONCAT(r.handle, '@', p.slug, '.example')],
  TO_HEX(SHA256(CONCAT(r.handle, '@', p.slug, '.example'))), p.pylon_account_id, r.portal_role, synced, marker
FROM prospect p
CROSS JOIN UNNEST([
  STRUCT(1 AS k, 'Data Platform Lead' AS title, 'data.lead' AS handle, 'admin' AS portal_role),
  (2, 'Analytics Engineer', 'analytics.engineer', 'member'),
  (3, 'IT Admin', 'it.admin', 'member')
]) r;

-- 2. New tickets: prospect trials, plus red and yellow customers' support story ----------------
CREATE TEMP TABLE agents AS
SELECT ARRAY_AGG(user_id ORDER BY user_id) AS ids
FROM `rosy-pivot-169701.staging.stg_pylon__users` WHERE NOT IFNULL(is_deactivated, FALSE);

CREATE TEMP TABLE teams AS
SELECT
  MAX(IF(name = 'Support Tier 1', team_id, NULL)) AS tier1,
  MAX(IF(name = 'Support Tier 2', team_id, NULL)) AS tier2,
  MAX(IF(name = 'Solutions', team_id, NULL)) AS solutions
FROM `rosy-pivot-169701.staging.stg_pylon__teams`;

-- Trial questions prospects ask while evaluating (title, product area, tags, priority).
CREATE TEMP TABLE trial_template AS
SELECT * FROM UNNEST([
  STRUCT(0 AS t, 'Help connecting our Snowflake warehouse for the trial' AS title, 'integrations' AS area, ['warehouse-connection', 'onboarding'] AS tags, 'normal' AS priority),
  (1, 'Security review: data retention and SOC 2 report', 'billing', ['onboarding'], 'normal'),
  (2, 'SSO setup with Okta for trial users', 'integrations', ['sso', 'onboarding'], 'high'),
  (3, 'Which tables should we document first?', 'context_layer', ['onboarding', 'how-to'], 'low'),
  (4, 'Agent returned the wrong revenue number in our demo', 'agent', ['bug'], 'high'),
  (5, 'How do we invite more trial users?', 'agent', ['how-to'], 'low'),
  (6, 'Slack app install needs workspace admin approval', 'integrations', ['slack', 'onboarding'], 'normal'),
  (7, 'Query timed out on our largest fact table', 'agent', ['performance'], 'normal'),
  (8, 'Can the trial use our dbt metric definitions?', 'context_layer', ['how-to'], 'normal'),
  (9, 'Trial extension and pricing for 50 seats', 'billing', ['billing'], 'normal'),
  (10, 'Service account permissions error on BigQuery', 'integrations', ['warehouse-connection', 'bug'], 'high'),
  (11, 'Agent ignored a business rule we added', 'context_layer', ['context-layer', 'bug'], 'normal')
]);

-- Everyday customer tickets, used for the extra red/yellow volume.
CREATE TEMP TABLE customer_template AS
SELECT * FROM UNNEST([
  STRUCT(0 AS t, 'Export answers to CSV is missing columns' AS title, 'agent' AS area, ['bug'] AS tags),
  (1, 'New analyst cannot see the finance workspace', 'agent', ['how-to']),
  (2, "Answer used last quarter's revenue definition", 'context_layer', ['context-layer', 'bug']),
  (3, 'Slack answers are slow this week', 'integrations', ['slack', 'performance']),
  (4, 'How do we add a new data domain?', 'context_layer', ['how-to']),
  (5, 'Invoice shows the wrong seat count', 'billing', ['billing'])
]);

-- Red and yellow accounts in the v1 health score on 2026-11-21. Listed, not queried, so a rerun
-- after the health rebuild picks the same accounts.
CREATE TEMP TABLE scored AS
SELECT s.account_id, s.health_band, x.source_account_id AS pylon_account_id
FROM UNNEST([
  STRUCT('acct_18201149983' AS account_id, 'red' AS health_band),  -- Brightline Commerce
  ('acct_18202520687', 'red'),     -- Bluefin Labs
  ('acct_18202535657', 'red'),     -- Beacon Retail
  ('acct_18200751737', 'red'),     -- Ripple Learning
  ('acct_18201741244', 'red'),     -- Fieldstone Pay
  ('acct_18200667251', 'yellow'),  -- Lattice Data
  ('acct_18201565835', 'yellow')   -- Cobalt Finance
]) s
JOIN `rosy-pivot-169701.core.xwalk_account` x ON x.source = 'pylon' AND x.account_id = s.account_id;

CREATE TEMP TABLE requester AS
SELECT pylon_account_id, ARRAY_AGG(contact_id ORDER BY FARM_FINGERPRINT(contact_id) LIMIT 3) AS ids
FROM `rosy-pivot-169701.staging.stg_pylon__contacts`
WHERE pylon_account_id IN (SELECT pylon_account_id FROM scored UNION ALL SELECT pylon_account_id FROM prospect)
GROUP BY 1;

-- One row per new ticket, before timestamps are derived. age_days = days before anchor it opened.
CREATE TEMP TABLE spec AS
-- 2a. Prospect trial tickets
SELECT
  CONCAT('trial:', p.account_id, ':', CAST(k AS STRING)) AS seed, p.pylon_account_id,
  tt.title, tt.area, tt.tags, tt.priority,
  rnd(CONCAT('age:', p.account_id, ':', CAST(k AS STRING))) * p.trial_days AS age_days,
  CASE WHEN rnd(CONCAT('ch:', p.account_id, ':', CAST(k AS STRING))) < 0.7 THEN 'slack'
       WHEN rnd(CONCAT('ch:', p.account_id, ':', CAST(k AS STRING))) < 0.9 THEN 'email' ELSE 'customer_portal' END AS channel,
  'solutions' AS team, FALSE AS escalated, FALSE AS force_reopen, CAST(NULL AS STRING) AS eng_state,
  CAST(NULL AS STRING) AS forced_state, 0.3 AS speed,  -- Solutions answers trials fast
  TRUE AS happy  -- CSAT skews 4-5
FROM prospect p
CROSS JOIN UNNEST(GENERATE_ARRAY(1, p.n_tickets)) k
JOIN trial_template tt ON tt.t = MOD(ABS(FARM_FINGERPRINT(CONCAT('tmpl:', p.account_id, ':', CAST(k AS STRING)))), 12)
UNION ALL
-- 2b. Red: an urgent incident escalated to engineering, still open after 8 to 12 days
SELECT CONCAT('incident:', s.account_id), s.pylon_account_id,
  ['Agent answers failing for every user since the warehouse migration',
   'Scheduled answers stopped posting to Slack',
   'Agent returns permission errors for the whole finance team'][OFFSET(MOD(ABS(FARM_FINGERPRINT(s.account_id)), 3))],
  'agent', ['bug', 'escalated'], 'urgent', 8 + 4 * rnd(CONCAT('inc-age:', s.account_id)), 'slack',
  'tier2', TRUE, FALSE, 'In Progress', 'waiting_on_you', 1.0, FALSE
FROM scored s WHERE s.health_band = 'red'
UNION ALL
-- 2c. Red: a high-priority bug that was resolved, came back, and was resolved again
SELECT CONCAT('reopen:', s.account_id), s.pylon_account_id, 'Wrong totals after the warehouse schema change',
  'context_layer', ['bug', 'sql-error'], 'high', 18 + 6 * rnd(CONCAT('reo-age:', s.account_id)), 'email',
  'tier1', FALSE, TRUE, NULL, NULL, 1.0, FALSE
FROM scored s WHERE s.health_band = 'red'
UNION ALL
-- 2d. Yellow: a bug left open for about 18 days
SELECT CONCAT('aging:', s.account_id), s.pylon_account_id, 'Scheduled report fails every Monday morning',
  'agent', ['bug', 'performance'], 'normal', 17.5 + rnd(CONCAT('aging-age:', s.account_id)), 'customer_portal',
  'tier1', FALSE, FALSE, NULL, 'waiting_on_you', 1.0, FALSE
FROM scored s WHERE s.health_band = 'yellow'
UNION ALL
-- 2e. Red and yellow: extra everyday tickets in the last 30 days (rising volume). Yellow accounts'
--     tickets get answered well, so they stay on watch rather than tipping into red.
SELECT CONCAT('volume:', s.account_id, ':', CAST(k AS STRING)), s.pylon_account_id, ct.title, ct.area, ct.tags,
  'normal', 28 * rnd(CONCAT('vol-age:', s.account_id, ':', CAST(k AS STRING))), 'slack',
  'tier1', FALSE, FALSE, NULL, NULL, 1.0, s.health_band = 'yellow'
FROM scored s
CROSS JOIN UNNEST(GENERATE_ARRAY(1, IF(s.health_band = 'red', 3, 2))) k
JOIN customer_template ct ON ct.t = MOD(ABS(FARM_FINGERPRINT(CONCAT('ctmpl:', s.account_id, ':', CAST(k AS STRING)))), 6);

CREATE TEMP TABLE ni AS
WITH base AS (
  SELECT
    s.*,
    uid(CONCAT('pylon-issue:', s.seed)) AS issue_id,
    TIMESTAMP_SUB(anchor, INTERVAL CAST(s.age_days * 86400 AS INT64) SECOND) AS created_at,
    CAST(fr_target(s.priority) * s.speed * (0.15 + 1.0 * rnd(CONCAT('fr:', s.seed))) AS INT64) AS fr_seconds,
    CAST(res_target(s.priority) * (0.2 + 1.1 * rnd(CONCAT('res:', s.seed))) AS INT64) AS res_seconds,
    rq.ids AS requesters,
    (SELECT ids FROM agents) AS agent_ids,
    CASE s.team WHEN 'tier2' THEN (SELECT tier2 FROM teams) WHEN 'solutions' THEN (SELECT solutions FROM teams)
      ELSE (SELECT tier1 FROM teams) END AS team_id
  FROM spec s
  LEFT JOIN requester rq USING (pylon_account_id)
),
timed AS (
  SELECT b.*,
    -- Open if it was told to stay open, or would only resolve after the data ends (a few recent
    -- trial tickets are also parked on hold).
    COALESCE(b.forced_state,
      IF(TIMESTAMP_ADD(b.created_at, INTERVAL b.res_seconds SECOND) > anchor,
         IF(b.fr_seconds > TIMESTAMP_DIFF(anchor, b.created_at, SECOND), 'new',
            ['waiting_on_you', 'waiting_on_customer'][OFFSET(MOD(ABS(FARM_FINGERPRINT(CONCAT('st:', b.seed))), 2))]),
         IF(STARTS_WITH(b.seed, 'trial:') AND b.age_days < 10 AND rnd(CONCAT('hold:', b.seed)) < 0.08, 'on_hold', 'closed'))
    ) AS state
  FROM base b
)
SELECT
  t.issue_id, t.seed, t.pylon_account_id, t.title, t.area, t.tags, t.priority, t.channel, t.team_id,
  t.escalated, t.force_reopen, t.eng_state, t.happy, t.state, t.state != 'closed' AS is_open, t.created_at,
  t.requesters[SAFE_OFFSET(MOD(ABS(FARM_FINGERPRINT(CONCAT('req:', t.seed))), GREATEST(ARRAY_LENGTH(t.requesters), 1)))] AS requester_id,
  t.agent_ids[OFFSET(MOD(ABS(FARM_FINGERPRINT(CONCAT('agent:', t.seed))), ARRAY_LENGTH(t.agent_ids)))] AS assignee_id,
  IF(t.state = 'new', NULL, TIMESTAMP_ADD(t.created_at, INTERVAL t.fr_seconds SECOND)) AS first_response_at,
  IF(t.state = 'new', NULL, t.fr_seconds) AS fr_seconds,
  IF(t.state = 'closed', TIMESTAMP_ADD(t.created_at, INTERVAL t.res_seconds SECOND), NULL) AS resolved_at,
  IF(t.state = 'closed', t.res_seconds, NULL) AS res_seconds,
  2 + MOD(ABS(FARM_FINGERPRINT(CONCAT('touch:', t.seed))), 7) AS touches,
  -- CSAT on about half of resolved tickets: 2 on the reopened bug, 4-5 when happy, else 3-4.
  IF(t.state = 'closed' AND rnd(CONCAT('csat?:', t.seed)) < 0.5,
     CASE WHEN t.force_reopen THEN 2
          WHEN t.happy THEN IF(rnd(CONCAT('csat:', t.seed)) < 0.65, 5, 4)
          ELSE 3 + MOD(ABS(FARM_FINGERPRINT(CONCAT('csat:', t.seed))), 2) END,
     NULL) AS csat
FROM timed t;

INSERT INTO `rosy-pivot-169701.staging.stg_pylon__issues`
  (issue_id, number, title, state, is_open, type, source, priority, pylon_account_id, requester_contact_id,
   assignee_user_id, team_id, parent_issue_id, created_at, updated_at, latest_message_at, first_response_at,
   resolved_at, first_response_seconds, resolution_seconds, first_response_breached, resolution_breached,
   number_of_touches, is_escalated, link, custom_fields, is_deleted, _synced_at, _loaded_at,
   business_hours_first_response_seconds, business_hours_resolution_seconds, time_in_status_seconds)
SELECT
  n.issue_id, 6000 + ROW_NUMBER() OVER (ORDER BY n.created_at, n.issue_id), n.title, n.state, n.is_open, 'ticket',
  n.channel, n.priority, n.pylon_account_id, n.requester_id, n.assignee_id, n.team_id, CAST(NULL AS STRING), n.created_at,
  -- Open tickets were last touched between their first response and the end of the data.
  IF(n.is_open,
     TIMESTAMP_SUB(anchor, INTERVAL CAST(rnd(CONCAT('upd:', n.seed)) *
       TIMESTAMP_DIFF(anchor, COALESCE(n.first_response_at, n.created_at), SECOND) * 0.5 AS INT64) SECOND),
     n.resolved_at) AS updated_at,
  CAST(NULL AS TIMESTAMP), n.first_response_at, n.resolved_at, n.fr_seconds, n.res_seconds,
  COALESCE(n.fr_seconds, TIMESTAMP_DIFF(anchor, n.created_at, SECOND)) > fr_target(n.priority),
  COALESCE(n.res_seconds, TIMESTAMP_DIFF(anchor, n.created_at, SECOND)) > res_target(n.priority),
  n.touches, n.escalated, CONCAT('https://app.usepylon.com/issues/', n.issue_id),
  JSON_OBJECT('priority', n.priority, 'product_area', n.area), FALSE, synced, marker,
  CAST(NULL AS INT64), CAST(NULL AS INT64), CAST(NULL AS JSON)
FROM ni n;

UPDATE `rosy-pivot-169701.staging.stg_pylon__issues` SET latest_message_at = updated_at
WHERE _loaded_at = marker;

INSERT INTO `rosy-pivot-169701.staging.stg_pylon__issue_tags` (issue_id, tag_value, tag_id, _loaded_at)
SELECT n.issue_id, tg.value, tg.tag_id, marker
FROM ni n, UNNEST(n.tags) tag
JOIN `rosy-pivot-169701.staging.stg_pylon__tags` tg ON tg.value = tag;

INSERT INTO `rosy-pivot-169701.staging.stg_pylon__survey_responses`
  (response_id, survey_id, survey_type, issue_id, pylon_account_id, contact_id, submitted_at, score, _synced_at, _loaded_at)
SELECT uid(CONCAT('pylon-csat:', n.seed)), 'srv_csat_default', 'csat', n.issue_id, n.pylon_account_id, n.requester_id,
  LEAST(TIMESTAMP_ADD(n.resolved_at, INTERVAL 2 + MOD(ABS(FARM_FINGERPRINT(CONCAT('sv:', n.seed))), 20) HOUR), anchor),
  n.csat, synced, marker
FROM ni n WHERE n.csat IS NOT NULL;

INSERT INTO `rosy-pivot-169701.staging.stg_pylon__issue_external_links`
  (issue_id, link_kind, source, external_id, key_or_reference, state, link, _synced_at, _loaded_at)
SELECT n.issue_id, 'external_issue', 'linear', uid(CONCAT('linear:', n.seed)),
  CONCAT('ENG-', CAST(5000 + MOD(ABS(FARM_FINGERPRINT(n.seed)), 900) AS STRING)), n.eng_state,
  CONCAT('https://linear.app/delfina/issue/ENG-', CAST(5000 + MOD(ABS(FARM_FINGERPRINT(n.seed)), 900) AS STRING)),
  synced, marker
FROM ni n WHERE n.eng_state IS NOT NULL;

UPDATE `rosy-pivot-169701.staging.stg_pylon__accounts` a
SET latest_customer_activity_at = l.last_at, latest_vendor_activity_at = l.last_at
FROM (SELECT pylon_account_id, MAX(updated_at) AS last_at FROM ni JOIN
        `rosy-pivot-169701.staging.stg_pylon__issues` USING (issue_id, pylon_account_id) GROUP BY 1) l
WHERE a.pylon_account_id = l.pylon_account_id AND a._loaded_at = marker;

-- 3. Lifecycle events for every Pylon issue ---------------------------------------------------
CREATE TEMP TABLE iss AS
WITH eng AS (
  SELECT issue_id, MIN(key_or_reference) AS eng_ref
  FROM `rosy-pivot-169701.staging.stg_pylon__issue_external_links` GROUP BY 1
),
i AS (
  SELECT
    i.issue_id, i.pylon_account_id, i.state, i.is_open, i.priority, i.requester_contact_id AS req,
    i.assignee_user_id AS asg, i.created_at, i.first_response_at, i.resolved_at, i.is_escalated,
    i.first_response_breached, i.resolution_breached, i.number_of_touches, e.eng_ref,
    LEAST(IF(i.is_open, i.updated_at, COALESCE(i.resolved_at, i.updated_at)), anchor) AS end_t,
    NOT i.is_open AND i.resolved_at IS NOT NULL
      AND (rnd(CONCAT('reopen:', i.issue_id)) < 0.06 OR i.issue_id IN (SELECT issue_id FROM ni WHERE force_reopen)) AS reopen,
    i.priority IN ('high', 'urgent') AND rnd(CONCAT('bump:', i.issue_id)) < 0.3 AS bump
  FROM `rosy-pivot-169701.staging.stg_pylon__issues` i
  LEFT JOIN eng e USING (issue_id)
  WHERE NOT IFNULL(i.is_deleted, FALSE)
)
SELECT i.*,
  GREATEST(TIMESTAMP_DIFF(end_t, created_at, SECOND), 0) AS dur,
  -- A reopened ticket is first resolved at 55% of its life and reopened at 65%.
  TIMESTAMP_ADD(created_at, INTERVAL CAST(0.55 * GREATEST(TIMESTAMP_DIFF(end_t, created_at, SECOND), 0) AS INT64) SECOND) AS r1,
  TIMESTAMP_ADD(created_at, INTERVAL CAST(0.65 * GREATEST(TIMESTAMP_DIFF(end_t, created_at, SECOND), 0) AS INT64) SECOND) AS r2
FROM i;

CREATE TEMP TABLE ev AS
WITH raw AS (
  -- created
  SELECT issue_id, 0 AS seq, 'created' AS event_type, CAST(NULL AS STRING) AS from_value, 'new' AS to_value,
    'customer' AS actor_type, req AS actor_id, created_at AS occurred_at
  FROM iss
  UNION ALL  -- routed to an agent within two minutes
  SELECT issue_id, 1, 'assigned', NULL, asg, 'system', NULL,
    TIMESTAMP_ADD(created_at, INTERVAL CAST(LEAST(120, dur / 2) AS INT64) SECOND)
  FROM iss WHERE asg IS NOT NULL
  UNION ALL  -- some high/urgent tickets started one level lower and were raised
  SELECT issue_id, 2, 'priority_changed', IF(priority = 'urgent', 'high', 'normal'), priority, 'agent', asg,
    TIMESTAMP_ADD(created_at, INTERVAL CAST(0.2 * dur AS INT64) SECOND)
  FROM iss WHERE bump
  UNION ALL
  SELECT issue_id, 3, 'first_response', NULL, NULL, 'agent', asg, first_response_at
  FROM iss WHERE first_response_at IS NOT NULL AND first_response_at <= end_t
  UNION ALL  -- the first reply hands the ticket to the customer
  SELECT issue_id, 4, 'state_changed', NULL, 'waiting_on_customer', 'agent', asg, first_response_at
  FROM iss WHERE first_response_at IS NOT NULL AND first_response_at <= end_t AND state != 'new'
  UNION ALL  -- back-and-forth: one flip per touch beyond the first three, at most four
  SELECT issue_id, 10 + j, 'state_changed', NULL,
    IF(MOD(j, 2) = 1, 'waiting_on_you', 'waiting_on_customer'),
    IF(MOD(j, 2) = 1, 'customer', 'agent'), IF(MOD(j, 2) = 1, req, asg),
    TIMESTAMP_ADD(first_response_at, INTERVAL CAST(
      j / (m + 1) * TIMESTAMP_DIFF(IF(reopen, r1, end_t), first_response_at, SECOND) AS INT64) SECOND)
  FROM (SELECT *, LEAST(GREATEST(IFNULL(number_of_touches, 0) - 3, 0), 4) AS m FROM iss),
    UNNEST(GENERATE_ARRAY(1, m)) j
  WHERE m > 0 AND first_response_at IS NOT NULL AND state != 'new' AND first_response_at < IF(reopen, r1, end_t)
  UNION ALL
  SELECT issue_id, 30, 'resolved', NULL, 'closed', 'agent', asg, r1 FROM iss WHERE reopen
  UNION ALL
  SELECT issue_id, 31, 'reopened', NULL, 'waiting_on_you', 'customer', req, r2 FROM iss WHERE reopen
  UNION ALL  -- final state: resolved, or the current open state
  SELECT issue_id, 50, IF(is_open, 'state_changed', 'resolved'), NULL, IF(is_open, state, 'closed'),
    IF(state = 'waiting_on_you', 'customer', 'agent'), IF(state = 'waiting_on_you', req, asg), end_t
  FROM iss
  UNION ALL
  SELECT issue_id, 20, 'escalated', NULL, 'Support Tier 2', 'agent', asg,
    TIMESTAMP_ADD(created_at, INTERVAL CAST(0.25 * dur AS INT64) SECOND)
  FROM iss WHERE is_escalated
  UNION ALL
  SELECT issue_id, 21, 'linked_to_engineering', NULL, eng_ref, 'agent', asg,
    TIMESTAMP_ADD(created_at, INTERVAL CAST(0.3 * dur AS INT64) SECOND)
  FROM iss WHERE eng_ref IS NOT NULL
  UNION ALL
  SELECT issue_id, 5, 'sla_breached', NULL, 'first_response', 'system', NULL,
    TIMESTAMP_ADD(created_at, INTERVAL fr_target(priority) SECOND)
  FROM iss WHERE first_response_breached
  UNION ALL
  SELECT issue_id, 6, 'sla_breached', NULL, 'resolution', 'system', NULL,
    TIMESTAMP_ADD(created_at, INTERVAL res_target(priority) SECOND)
  FROM iss WHERE resolution_breached
  UNION ALL
  SELECT s.issue_id, 60, 'csat_submitted', NULL, CAST(s.score AS STRING), 'customer', s.contact_id, s.submitted_at
  FROM `rosy-pivot-169701.staging.stg_pylon__survey_responses` s
  JOIN iss USING (issue_id)
  WHERE s.issue_id IS NOT NULL
),
clamped0 AS (
  -- Nothing happens before the ticket opens or after the data ends.
  SELECT r.* REPLACE (LEAST(GREATEST(r.occurred_at, i.created_at), anchor) AS occurred_at),
    r.event_type IN ('created', 'state_changed', 'resolved', 'reopened') AS is_state
  FROM raw r JOIN iss i USING (issue_id)
),
clamped AS (
  -- State events that land on the same second are spread one second apart, in seq order, so
  -- readers can order the trail by occurred_at alone. Ties at the anchor are pushed back instead.
  SELECT c.* REPLACE (
    IF(NOT c.is_state, c.occurred_at,
      IF(c.occurred_at >= anchor,
        TIMESTAMP_SUB(c.occurred_at, INTERVAL n_tie - k SECOND),
        TIMESTAMP_ADD(c.occurred_at, INTERVAL k - 1 SECOND))) AS occurred_at)
  FROM (
    SELECT *,
      ROW_NUMBER() OVER (PARTITION BY issue_id, is_state, occurred_at ORDER BY seq) AS k,
      COUNT(*) OVER (PARTITION BY issue_id, is_state, occurred_at) AS n_tie
    FROM clamped0) c
),
chained AS (
  SELECT c.*,
    IF(c.is_state, LAG(c.to_value) OVER (PARTITION BY c.issue_id, c.is_state ORDER BY c.occurred_at, c.seq), c.from_value) AS prev
  FROM clamped c
)
SELECT issue_id, seq, event_type, prev AS from_value, to_value, actor_type, actor_id, occurred_at
FROM chained
WHERE NOT (is_state AND event_type = 'state_changed' AND prev = to_value);  -- drop no-op changes

TRUNCATE TABLE `rosy-pivot-169701.staging.stg_pylon__issue_events`;
INSERT INTO `rosy-pivot-169701.staging.stg_pylon__issue_events`
  (event_id, issue_id, pylon_account_id, event_type, from_value, to_value, actor_type, actor_id, occurred_at, _loaded_at)
SELECT uid(CONCAT('pylon-event:', e.issue_id, ':', CAST(e.seq AS STRING), ':', e.event_type)), e.issue_id,
  i.pylon_account_id, e.event_type, e.from_value, e.to_value, e.actor_type, e.actor_id, e.occurred_at, marker
FROM ev e JOIN iss i USING (issue_id);

-- 4. Tool-neutral core tables ------------------------------------------------------------------
TRUNCATE TABLE `rosy-pivot-169701.core.fct_support_ticket`;
INSERT INTO `rosy-pivot-169701.core.fct_support_ticket`
SELECT
  CONCAT('pylon:', i.issue_id) AS ticket_id, 'pylon' AS source, i.issue_id AS source_ticket_id, i.number AS ticket_number,
  x.account_id,
  CASE d.lifecycle_stage WHEN 'customer' THEN 'customer' WHEN 'opportunity' THEN 'prospect' ELSE 'other' END,
  i.title, i.source AS channel,
  CASE
    WHEN i.priority = 'urgent' AND i.is_escalated THEN 'incident'
    WHEN 'feature-request' IN UNNEST(tg.tags) THEN 'feature_request'
    WHEN 'billing' IN UNNEST(tg.tags) THEN 'billing'
    WHEN EXISTS (SELECT 1 FROM UNNEST(tg.tags) t WHERE t IN ('bug', 'sql-error', 'performance', 'warehouse-connection')) THEN 'bug'
    WHEN 'onboarding' IN UNNEST(tg.tags) THEN 'onboarding'
    ELSE 'question'
  END AS ticket_type,
  JSON_VALUE(i.custom_fields, '$.product_area') AS product_area,
  i.priority, i.state, i.is_open, i.is_escalated, IFNULL(ro.n, 0) AS reopen_count,
  l.link AS engineering_link, l.state AS engineering_state,
  i.requester_contact_id, i.assignee_user_id, t.name AS team_name,
  i.created_at, i.first_response_at, i.resolved_at,
  i.first_response_seconds / 60 AS first_response_minutes, i.resolution_seconds / 3600 AS resolution_hours,
  i.first_response_breached, i.resolution_breached, sv.score AS csat_score, i.link, marker
FROM `rosy-pivot-169701.staging.stg_pylon__issues` i
LEFT JOIN `rosy-pivot-169701.core.xwalk_account` x ON x.source = 'pylon' AND x.source_account_id = i.pylon_account_id
LEFT JOIN `rosy-pivot-169701.core.dim_account` d ON d.account_id = x.account_id
LEFT JOIN `rosy-pivot-169701.staging.stg_pylon__teams` t ON t.team_id = i.team_id
LEFT JOIN (SELECT issue_id, ARRAY_AGG(tag_value) AS tags FROM `rosy-pivot-169701.staging.stg_pylon__issue_tags` GROUP BY 1) tg
  ON tg.issue_id = i.issue_id
LEFT JOIN (SELECT issue_id, ANY_VALUE(link) AS link, ANY_VALUE(state) AS state
           FROM `rosy-pivot-169701.staging.stg_pylon__issue_external_links` GROUP BY 1) l ON l.issue_id = i.issue_id
LEFT JOIN (SELECT issue_id, ARRAY_AGG(score ORDER BY submitted_at DESC LIMIT 1)[OFFSET(0)] AS score
           FROM `rosy-pivot-169701.staging.stg_pylon__survey_responses` WHERE issue_id IS NOT NULL GROUP BY 1) sv
  ON sv.issue_id = i.issue_id
LEFT JOIN (SELECT issue_id, COUNT(*) AS n FROM `rosy-pivot-169701.staging.stg_pylon__issue_events`
           WHERE event_type = 'reopened' GROUP BY 1) ro ON ro.issue_id = i.issue_id
WHERE NOT IFNULL(i.is_deleted, FALSE);

TRUNCATE TABLE `rosy-pivot-169701.core.fct_support_ticket_event`;
INSERT INTO `rosy-pivot-169701.core.fct_support_ticket_event`
SELECT e.event_id, t.ticket_id, 'pylon', t.account_id, e.event_type, e.from_value, e.to_value, e.actor_type,
  e.actor_id, e.occurred_at, marker
FROM `rosy-pivot-169701.staging.stg_pylon__issue_events` e
JOIN `rosy-pivot-169701.core.fct_support_ticket` t ON t.source = 'pylon' AND t.source_ticket_id = e.issue_id;
