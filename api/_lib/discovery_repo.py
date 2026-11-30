"""BigQuery implementation of DiscoveryRepo (dataset cs_pov, table discovery_session).
Reuses the PoV repo's client, deadline and retry. Every statement is parameterized; the only
names put into SQL text come from COLUMNS below, never from a request."""

from __future__ import annotations

import json
from typing import Any

from .discovery_sql import COLUMNS, build_live, build_note_insert, build_note_remove, build_update, participant_sql
from .pov_bigquery import pov_table
from .pov_repo import BigQueryPovRepo, _param

SELECT = (
    "session_id, title, company_name, account_id, pov_id, framing_question, status, facilitator_email, "
    "scheduled_at, held_at, TO_JSON_STRING(board) AS board, note_count, use_case_count, version, last_save_id, "
    "created_by, created_at, updated_by, updated_at"
)
def _count(where: str = "") -> str:
    return f"(SELECT COUNT(*) FROM `{pov_table('discovery_note')}` n WHERE n.session_id = s.session_id AND n.deleted_at IS NULL{where})"


def _list_select() -> str:
    ideas = _count(" AND n.hat = 'green'")  # the points written under the Green hat are the use cases
    select = SELECT.replace("note_count, use_case_count", f"{_count()} AS note_count, {ideas} AS use_case_count")
    assert " AS use_case_count" in select, "SELECT no longer lists note_count, use_case_count together"
    return select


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
            # The counts are counted, not read from the stored columns (nothing keeps those current).
            f"SELECT {_list_select()} FROM `{pov_table('discovery_session')}` s WHERE s.deleted_at IS NULL "
            "ORDER BY s.updated_at DESC LIMIT 200",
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

    # -- the live run -----------------------------------------------------------------

    def live(self, session_id: str) -> dict[str, Any] | None:
        """The session row plus `notes` (every live point) and `server_time`, in one query."""
        rows = self._run(
            build_live(pov_table("discovery_session"), pov_table("discovery_note"), SELECT),
            [_param("session_id", "STRING", session_id)],
        )
        if not rows:
            return None
        out = _row(rows[0])
        out["notes"] = [dict(n) for n in out.get("notes") or []]
        return out

    def participant_sessions(self, email: str) -> list[dict[str, Any]]:
        table = pov_table("discovery_session")
        rows = self._run(
            f"SELECT {SELECT} FROM `{table}` WHERE session_id IN ({participant_sql(table)}) ORDER BY updated_at DESC LIMIT 50",
            [_param("email", "STRING", email.strip().lower())],
        )
        return [_row(r) for r in rows]

    def add_note(self, *, session_id: str, note_id: str, step: str, body: str, email: str, name: str, kind: str) -> None:
        self._run(
            build_note_insert(pov_table("discovery_session"), pov_table("discovery_note")),
            [_param(k, "STRING", v) for k, v in (
                ("session_id", session_id), ("note_id", note_id), ("hat", step), ("body", body),
                ("email", email.strip().lower()), ("name", name), ("kind", kind))],
            retry=True,
        )

    def remove_note(self, *, session_id: str, note_id: str, email: str, own_only: bool) -> None:
        self._run(
            build_note_remove(pov_table("discovery_note"), own_only),
            [_param("session_id", "STRING", session_id), _param("note_id", "STRING", note_id),
             _param("email", "STRING", email.strip().lower())],
            retry=True,
        )
