-- Checks for the support ticket tables. Run after 2026-12-20_support_tickets_mock.sql.
-- Each ASSERT stops the script with its message if the data breaks the rule.

-- Every ticket made it to core, and every mapped Pylon account resolved to an account_id.
ASSERT (SELECT COUNT(*) FROM `rosy-pivot-169701.core.fct_support_ticket`)
     = (SELECT COUNT(*) FROM `rosy-pivot-169701.staging.stg_pylon__issues` WHERE NOT IFNULL(is_deleted, FALSE))
  AS 'core.fct_support_ticket row count differs from staging';
ASSERT (SELECT COUNT(*) FROM `rosy-pivot-169701.core.fct_support_ticket` t
        JOIN `rosy-pivot-169701.staging.stg_pylon__issues` i ON i.issue_id = t.source_ticket_id
        JOIN `rosy-pivot-169701.core.xwalk_account` x ON x.source = 'pylon' AND x.source_account_id = i.pylon_account_id
        WHERE x.account_id IS NOT NULL AND t.account_id IS NULL) = 0
  AS 'a ticket on a mapped Pylon account has no account_id';

-- Every ticket opens with exactly one created event, and nothing happens before it.
ASSERT (SELECT COUNT(*) FROM (
          SELECT t.ticket_id FROM `rosy-pivot-169701.core.fct_support_ticket` t
          LEFT JOIN `rosy-pivot-169701.core.fct_support_ticket_event` e
            ON e.ticket_id = t.ticket_id AND e.event_type = 'created' AND e.occurred_at = t.created_at
          GROUP BY 1 HAVING COUNT(e.event_id) != 1)) = 0
  AS 'a ticket does not have exactly one created event at created_at';
ASSERT (SELECT COUNT(*) FROM `rosy-pivot-169701.core.fct_support_ticket_event` e
        JOIN `rosy-pivot-169701.core.fct_support_ticket` t USING (ticket_id)
        WHERE e.occurred_at < t.created_at OR e.occurred_at > TIMESTAMP '2026-11-21 23:00:00+00') = 0
  AS 'an event falls before its ticket opened or after the data ends';

-- State events on one ticket never share a second, so the trail can be ordered by occurred_at alone.
ASSERT (SELECT COUNT(*) FROM (
          SELECT ticket_id, occurred_at FROM `rosy-pivot-169701.core.fct_support_ticket_event`
          WHERE event_type IN ('created', 'state_changed', 'resolved', 'reopened')
          GROUP BY 1, 2 HAVING COUNT(*) > 1)) = 0
  AS 'two state events on one ticket share a timestamp';

-- Every event trail ends in the ticket's current state.
ASSERT (SELECT COUNT(*) FROM (
          SELECT t.ticket_id, t.state,
            ARRAY_AGG(e.to_value ORDER BY e.occurred_at DESC LIMIT 1)[OFFSET(0)] AS last_state
          FROM `rosy-pivot-169701.core.fct_support_ticket` t
          JOIN `rosy-pivot-169701.core.fct_support_ticket_event` e USING (ticket_id)
          WHERE e.event_type IN ('created', 'state_changed', 'resolved', 'reopened')
          GROUP BY 1, 2)
        WHERE last_state != state) = 0
  AS 'an event trail does not end in the current state of its ticket';

-- State changes chain: each one starts where the previous one ended.
ASSERT (SELECT COUNT(*) FROM (
          SELECT e.to_value, e.from_value,
            LAG(e.to_value) OVER (PARTITION BY e.ticket_id ORDER BY e.occurred_at) AS prev
          FROM `rosy-pivot-169701.core.fct_support_ticket_event` e
          WHERE e.event_type IN ('created', 'state_changed', 'resolved', 'reopened'))
        WHERE prev IS NOT NULL AND from_value IS DISTINCT FROM prev) = 0
  AS 'a state change does not start from the previous state';

-- Closed tickets are resolved; open ones are not.
ASSERT (SELECT COUNTIF(is_open = (resolved_at IS NOT NULL)) FROM `rosy-pivot-169701.core.fct_support_ticket`) = 0
  AS 'is_open disagrees with resolved_at';

-- Every prospect now has trial tickets.
ASSERT (SELECT COUNT(*) FROM `rosy-pivot-169701.core.dim_account` d
        WHERE d.lifecycle_stage = 'opportunity' AND NOT IFNULL(d.is_deleted, FALSE)
          AND d.account_id NOT IN (SELECT account_id FROM `rosy-pivot-169701.core.fct_support_ticket` WHERE account_id IS NOT NULL)) = 0
  AS 'a prospect has no tickets';

SELECT 'all support ticket checks passed' AS result;
