"""SQL text for discovery sessions. Pure: no BigQuery import, so the tests can read it."""

from __future__ import annotations

from typing import Any

# Columns a patch may set, with their BigQuery types. The only names that reach SQL text.
COLUMNS = {"title": "STRING", "framing_question": "STRING", "facilitator_email": "STRING", "scheduled_at": "TIMESTAMP"}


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
