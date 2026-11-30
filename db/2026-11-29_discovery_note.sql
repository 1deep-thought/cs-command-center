-- Run once in BigQuery (project rosy-pivot-169701) BEFORE deploying the Discovery "Run" screen.
-- The discovery_session table (one row per session) was created separately on 2026-11-29.

-- One row per point a participant adds during a discovery session. Rows are only ever added;
-- removing a point sets deleted_at. Several people add points at the same moment, which is why
-- points are rows here and not part of the session's board document.
CREATE TABLE IF NOT EXISTS `rosy-pivot-169701.cs_pov.discovery_note` (
  session_id STRING NOT NULL,
  note_id STRING NOT NULL,        -- chosen by the browser, so a retried save never adds a point twice
  hat STRING NOT NULL,            -- 'blue_open' | 'white' | 'green' | 'red' | 'yellow' | 'black' | 'blue_close'
  body STRING NOT NULL,           -- the point, as typed
  author_email STRING NOT NULL,   -- lowercased sign-in email
  author_name STRING,             -- shown beside the point
  author_kind STRING NOT NULL,    -- 'delphina' | 'participant'
  created_at TIMESTAMP NOT NULL,
  deleted_at TIMESTAMP,
  deleted_by STRING
) CLUSTER BY session_id;
