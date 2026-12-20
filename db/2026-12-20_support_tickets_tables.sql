-- Support tickets as a health score input: lifecycle tables (project rosy-pivot-169701).
-- Run once, before 2026-12-20_support_tickets_mock.sql. Ran on 2026-12-20.
--
-- staging.stg_pylon__issue_events  raw Pylon lifecycle, one row per change to an issue
-- core.fct_support_ticket          tool-neutral ticket, current state, keyed to our account_id
-- core.fct_support_ticket_event    tool-neutral lifecycle, one row per transition
--
-- The core tables carry a `source` column ('pylon' today; 'decimal' or another help desk later)
-- so the health score reads one shape whichever tool a customer's tickets live in.
-- No message bodies are stored anywhere: titles and metadata only, to keep customer PII out.

-- One row per change to a Pylon issue, shaped like Pylon's issue webhooks.
CREATE TABLE IF NOT EXISTS `rosy-pivot-169701.staging.stg_pylon__issue_events` (
  event_id STRING NOT NULL,
  issue_id STRING NOT NULL,
  pylon_account_id STRING,
  event_type STRING NOT NULL,   -- created | assigned | first_response | state_changed | priority_changed | escalated
                                -- | linked_to_engineering | sla_breached | resolved | reopened | csat_submitted
  from_value STRING,            -- e.g. previous state or priority
  to_value STRING,              -- e.g. new state, priority, assignee id, CSAT score, SLA kind
  actor_type STRING,            -- customer | agent | system
  actor_id STRING,              -- Pylon contact id (customer) or user id (agent); null for system
  occurred_at TIMESTAMP NOT NULL,
  _loaded_at TIMESTAMP
)
PARTITION BY DATE(occurred_at)
CLUSTER BY pylon_account_id, issue_id
OPTIONS (description = 'MOCK DATA. Pylon issue lifecycle events, one row per change to an issue.');

-- One row per support ticket, current state. Grain: (source, source_ticket_id).
CREATE TABLE IF NOT EXISTS `rosy-pivot-169701.core.fct_support_ticket` (
  ticket_id STRING NOT NULL,              -- '<source>:<source_ticket_id>'
  source STRING NOT NULL,                 -- pylon | decimal
  source_ticket_id STRING NOT NULL,
  ticket_number INT64,                    -- the number people quote ("#4821")
  account_id STRING,                      -- core.dim_account; null if the support account is unmapped
  lifecycle_stage_at_open STRING,         -- customer | prospect | other
  title STRING,
  channel STRING,                         -- slack | email | customer_portal | chat_widget | teams
  ticket_type STRING,                     -- question | bug | incident | feature_request | onboarding | billing
  product_area STRING,
  priority STRING,                        -- low | normal | high | urgent (current)
  state STRING,                           -- new | waiting_on_you | waiting_on_customer | on_hold | closed
  is_open BOOL,
  is_escalated BOOL,
  reopen_count INT64,
  engineering_link STRING,                -- linked Linear/Jira issue, if any
  engineering_state STRING,
  requester_id STRING,                    -- source contact id
  assignee_id STRING,                     -- source agent id
  team_name STRING,
  created_at TIMESTAMP NOT NULL,
  first_response_at TIMESTAMP,
  resolved_at TIMESTAMP,                  -- last resolution (after any reopen)
  first_response_minutes FLOAT64,
  resolution_hours FLOAT64,
  first_response_breached BOOL,
  resolution_breached BOOL,
  csat_score INT64,                       -- 1..5, latest survey on this ticket
  link STRING,                            -- deep link into the help desk
  _loaded_at TIMESTAMP
)
PARTITION BY DATE(created_at)
CLUSTER BY account_id, ticket_id
OPTIONS (description = 'MOCK DATA. One row per support ticket (Pylon today), current state, keyed to account_id.');

-- One row per ticket lifecycle transition. Grain: event_id.
CREATE TABLE IF NOT EXISTS `rosy-pivot-169701.core.fct_support_ticket_event` (
  event_id STRING NOT NULL,
  ticket_id STRING NOT NULL,              -- core.fct_support_ticket.ticket_id
  source STRING NOT NULL,
  account_id STRING,
  event_type STRING NOT NULL,             -- same vocabulary as stg_pylon__issue_events
  from_value STRING,
  to_value STRING,
  actor_type STRING,                      -- customer | agent | system
  actor_id STRING,
  occurred_at TIMESTAMP NOT NULL,
  _loaded_at TIMESTAMP
)
PARTITION BY DATE(occurred_at)
CLUSTER BY account_id, ticket_id
OPTIONS (description = 'MOCK DATA. Support ticket lifecycle, one row per transition, keyed to account_id.');
