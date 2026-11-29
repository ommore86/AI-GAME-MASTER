"""SQLite state persistence and JSONL turn logging."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.models import WorldSessionState


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class GameStore:
    """Persists active sessions, named save slots, and turn debug logs."""

    def __init__(self, db_path: Path, turn_log_path: Path) -> None:
        self.db_path = db_path
        self.turn_log_path = turn_log_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.turn_log_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=10.0)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS sessions (
                    session_id TEXT PRIMARY KEY,
                    state_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS saves (
                    save_name TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL,
                    state_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS turn_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL,
                    turn_number INTEGER NOT NULL,
                    user_input TEXT NOT NULL,
                    debug_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.commit()

    def save_session(self, session_id: str, state: WorldSessionState) -> None:
        payload = state.model_dump_json()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO sessions (session_id, state_json, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(session_id) DO UPDATE SET
                    state_json = excluded.state_json,
                    updated_at = excluded.updated_at
                """,
                (session_id, payload, _utc_now()),
            )
            conn.commit()

    def load_session(self, session_id: str) -> WorldSessionState | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT state_json FROM sessions WHERE session_id = ?",
                (session_id,),
            ).fetchone()
        if row is None:
            return None
        return WorldSessionState.model_validate_json(row["state_json"])

    def clear_turn_logs(self, session_id: str) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM turn_logs WHERE session_id = ?", (session_id,))
            conn.commit()

    def save_slot(self, save_name: str, session_id: str, state: WorldSessionState) -> None:
        payload = state.model_dump_json()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO saves (save_name, session_id, state_json, created_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(save_name) DO UPDATE SET
                    session_id = excluded.session_id,
                    state_json = excluded.state_json,
                    created_at = excluded.created_at
                """,
                (save_name, session_id, payload, _utc_now()),
            )
            conn.commit()

    def list_saves(self) -> list[dict[str, str]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT save_name, session_id, created_at FROM saves ORDER BY created_at DESC"
            ).fetchall()
        return [
            {
                "save_name": str(r["save_name"]),
                "session_id": str(r["session_id"]),
                "created_at": str(r["created_at"]),
            }
            for r in rows
        ]

    def load_slot(self, save_name: str) -> WorldSessionState | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT state_json FROM saves WHERE save_name = ?",
                (save_name,),
            ).fetchone()
        if row is None:
            return None
        return WorldSessionState.model_validate_json(row["state_json"])

    def log_turn(
        self,
        session_id: str,
        turn_number: int,
        user_input: str,
        debug_record: dict[str, Any],
    ) -> None:
        now = _utc_now()
        debug_str = json.dumps(debug_record, ensure_ascii=False)
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO turn_logs (session_id, turn_number, user_input, debug_json, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (session_id, turn_number, user_input, debug_str, now),
            )
            conn.commit()

        line = json.dumps(
            {
                "timestamp": now,
                "session_id": session_id,
                "turn": turn_number,
                "input": user_input,
                **debug_record,
            },
            ensure_ascii=False,
        )
        with self.turn_log_path.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")

    def get_turn_logs(self, session_id: str, limit: int = 50) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT turn_number, user_input, debug_json, created_at
                FROM turn_logs
                WHERE session_id = ?
                ORDER BY id DESC
                LIMIT ?
                """,
                (session_id, limit),
            ).fetchall()
        results: list[dict[str, Any]] = []
        for r in reversed(rows):
            results.append(
                {
                    "turn": int(r["turn_number"]),
                    "input": str(r["user_input"]),
                    "created_at": str(r["created_at"]),
                    **json.loads(r["debug_json"]),
                }
            )
        return results

