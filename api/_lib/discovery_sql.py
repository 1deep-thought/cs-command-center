"""SQL text for discovery sessions. Pure: no BigQuery import, so the tests can read it."""

from __future__ import annotations

from typing import Any

# Columns a patch may set, with their BigQuery types. The only names that reach SQL text.
COLUMNS = {
    "title": "STRING", "framing_question": "STRING", "facilitator_email": "STRING", "scheduled_at": "TIMESTAMP",
    # Set by the run controls only (discovery_live.control), never by a patch from a form.
    "status": "STRING", "held_at": "TIMESTAMP",
}


def build_update(table: str, columns: dict[str, Any], with_board: bool) -> str:
    """One versioned UPDATE: it changes nothing unless the row is still at @base_version."""
    unknown = set(columns) - set(COLUMNS)
    if unknown:
        raise ValueError(f"not a session column: {sorted(unknown)}")
    sets = [f"{name} = @v_{name}" for name in columns]
    if with_board:
        sets.append("board = PARSE_JSON(@board)")
    sets += ["version = version + 1", "last_save_id = @op_id", "updated_by = @actor", "updated_at = CURRENT_TIMESTAMP()"]
    return f"UPDATE `{table}` SET {', '.join(sets)} WHERE session_id = @session_id AND version = @base_version AND deleted_at IS NULL"


def participant_sql(session_table: str) -> str:
    """Rows (one per session) where @email is listed as a participant. The one rule for "this
    person takes part": used at sign-in and for the list of someone's sessions."""
    return (
        f"SELECT s.session_id FROM `{session_table}` s WHERE s.deleted_at IS NULL AND EXISTS ("
        "SELECT 1 FROM UNNEST(JSON_QUERY_ARRAY(s.board, '$.participants')) p "
        "WHERE LOWER(JSON_VALUE(p, '$.email')) = @email)"
    )


def build_live(session_table: str, note_table: str, select: str) -> str:
    """The session and every live point in one read: what each screen asks for every few seconds."""
    return (
        f"SELECT {select}, CURRENT_TIMESTAMP() AS server_time, ARRAY(SELECT AS STRUCT note_id, hat, body, author_email, "
        f"author_name, author_kind, created_at FROM `{note_table}` WHERE session_id = @session_id AND deleted_at IS NULL "
        f"ORDER BY created_at, note_id LIMIT 1000) AS notes FROM `{session_table}` "
        "WHERE session_id = @session_id AND deleted_at IS NULL LIMIT 1"
    )


def build_note_insert(session_table: str, note_table: str) -> str:
    """Adds a point only while the session is running, and only once per note_id (a retried
    save adds nothing)."""
    return (
        f"INSERT INTO `{note_table}` (session_id, note_id, hat, body, author_email, author_name, author_kind, created_at) "
        "SELECT @session_id, @note_id, @hat, @body, @email, @name, @kind, CURRENT_TIMESTAMP() "
        f"FROM `{session_table}` s WHERE s.session_id = @session_id AND s.deleted_at IS NULL AND s.status = 'running' "
        f"AND NOT EXISTS (SELECT 1 FROM `{note_table}` WHERE session_id = @session_id AND note_id = @note_id)"
    )


def build_note_remove(note_table: str, own_only: bool) -> str:
    """Takes a point off the board. A participant can remove only their own."""
    mine = " AND author_email = @email" if own_only else ""
    return (
        f"UPDATE `{note_table}` SET deleted_at = CURRENT_TIMESTAMP(), deleted_by = @email "
        f"WHERE session_id = @session_id AND note_id = @note_id AND deleted_at IS NULL{mine}"
    )
