"""BigQuery implementation of DiscoveryRepo (dataset cs_pov, table discovery_session).
Reuses the PoV repo's client, deadline and retry. Every statement is parameterized; the only
names put into SQL text come from COLUMNS below, never from a request."""

from __future__ import annotations

import json
from typing import Any

from .discovery_sql import COLUMNS, build_update
from .pov_bigquery import pov_table
from .pov_repo import BigQueryPovRepo, _param

SELECT = (
    "session_id, title, company_name, account_id, pov_id, framing_question, status, facilitator_email, "
    "scheduled_at, held_at, TO_JSON_STRING(board) AS board, note_count, use_case_count, version, last_save_id, "
    "created_by, created_at, updated_by, updated_at"
)
def _row(row: Any) -> dict[str, Any]:
    out = dict(row.items())
    raw = out.get("board")
    try:
        out["board"] = json.loads(raw) if isinstance(raw, str) else raw
    except ValueError:
        out["board"] = None
    return out


class BigQueryDiscoveryRepo(BigQueryPovRepo):
    def list_sessions(self) -> list[dict[str, Any]]:
        rows = self._run(
            f"SELECT {SELECT} FROM `{pov_table('discovery_session')}` WHERE deleted_at IS NULL "
            "ORDER BY updated_at DESC LIMIT 200",
            [],
        )
        return [_row(r) for r in rows]

    def get_session(self, session_id: str) -> dict[str, Any] | None:
        rows = self._run(
            f"SELECT {SELECT} FROM `{pov_table('discovery_session')}` "
            "WHERE session_id = @session_id AND deleted_at IS NULL LIMIT 1",
            [_param("session_id", "STRING", session_id)],
        )
        return _row(rows[0]) if rows else None

    def insert_session(self, row: dict[str, Any]) -> None:
        table = pov_table("discovery_session")
        # NOT EXISTS: a retried create (same id) adds nothing.
        self._run(
            f"INSERT INTO `{table}` (session_id, title, company_name, account_id, pov_id, framing_question, status, "
            "facilitator_email, board, note_count, use_case_count, version, last_save_id, created_by, created_at, "
            "updated_by, updated_at) "
            "SELECT @session_id, @title, @company_name, @account_id, @pov_id, @framing_question, @status, "
            "@facilitator_email, PARSE_JSON(@board), 0, 0, 1, @session_id, @actor, CURRENT_TIMESTAMP(), @actor, "
            f"CURRENT_TIMESTAMP() FROM (SELECT 1) WHERE NOT EXISTS (SELECT 1 FROM `{table}` WHERE session_id = @session_id)",
            [
                *[_param(k, "STRING", row[k]) for k in (
                    "session_id", "title", "company_name", "account_id", "pov_id", "framing_question", "status",
                    "facilitator_email", "actor")],
                _param("board", "STRING", json.dumps(row["board"], sort_keys=True)),
            ],
            retry=True,
        )

    def update_session(self, session_id: str, *, base_version: int, op_id: str, actor: str, columns: dict[str, Any], board: dict[str, Any] | None) -> None:
        params = [
            _param("session_id", "STRING", session_id), _param("base_version", "INT64", base_version),
            _param("op_id", "STRING", op_id), _param("actor", "STRING", actor),
            *[_param(f"v_{name}", COLUMNS[name], value) for name, value in columns.items()],
        ]
        if board is not None:
            params.append(_param("board", "STRING", json.dumps(board, sort_keys=True)))
        self._run(build_update(pov_table('discovery_session'), columns, board is not None), params, retry=True)

    def remove_session(self, session_id: str, *, base_version: int, op_id: str, actor: str) -> None:
        self._run(
            f"UPDATE `{pov_table('discovery_session')}` SET deleted_at = CURRENT_TIMESTAMP(), last_save_id = @op_id, "
            "updated_by = @actor, updated_at = CURRENT_TIMESTAMP() "
            "WHERE session_id = @session_id AND version = @base_version AND deleted_at IS NULL",
            [
                _param("session_id", "STRING", session_id), _param("base_version", "INT64", base_version),
                _param("op_id", "STRING", op_id), _param("actor", "STRING", actor),
            ],
            retry=True,
        )
