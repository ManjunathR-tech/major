import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from gateway.protocol import AccidentEvent


class AccidentStore:
    def __init__(self, database_path: Path):
        self.database_path = database_path
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database_path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        connection = self._connect()
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def _initialize(self) -> None:
        with self._connection() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS accidents (
                    accident_id TEXT PRIMARY KEY,
                    latitude REAL NOT NULL,
                    longitude REAL NOT NULL,
                    priority TEXT NOT NULL,
                    received_at TEXT NOT NULL,
                    raw_message TEXT NOT NULL,
                    upload_status TEXT NOT NULL DEFAULT 'pending'
                );

                CREATE TABLE IF NOT EXISTS outbox (
                    accident_id TEXT PRIMARY KEY REFERENCES accidents(accident_id),
                    payload_json TEXT NOT NULL,
                    attempts INTEGER NOT NULL DEFAULT 0,
                    next_attempt_at TEXT NOT NULL,
                    last_error TEXT
                );
                """
            )

    def record_accident(self, event: AccidentEvent) -> bool:
        """Persist an event once. Return False when its ID was already recorded."""
        with self._connection() as connection:
            cursor = connection.execute(
                """
                INSERT OR IGNORE INTO accidents
                    (accident_id, latitude, longitude, priority, received_at, raw_message)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    event.accident_id,
                    event.latitude,
                    event.longitude,
                    event.priority,
                    event.received_at,
                    event.raw_message,
                ),
            )
            if cursor.rowcount == 0:
                return False

            connection.execute(
                """
                INSERT INTO outbox (accident_id, payload_json, next_attempt_at)
                VALUES (?, ?, ?)
                """,
                (
                    event.accident_id,
                    json.dumps(event.to_payload(), separators=(",", ":")),
                    event.received_at,
                ),
            )
            return True

    def get_due_upload(self, now: datetime | None = None) -> dict[str, Any] | None:
        current_time = (now or datetime.now(timezone.utc)).isoformat()
        with self._connection() as connection:
            row = connection.execute(
                """
                SELECT accident_id, payload_json, attempts
                FROM outbox
                WHERE next_attempt_at <= ?
                ORDER BY next_attempt_at, accident_id
                LIMIT 1
                """,
                (current_time,),
            ).fetchone()
        if row is None:
            return None
        return {
            "accident_id": row["accident_id"],
            "payload": json.loads(row["payload_json"]),
            "attempts": row["attempts"],
        }

    def mark_uploaded(self, accident_id: str) -> None:
        with self._connection() as connection:
            connection.execute("DELETE FROM outbox WHERE accident_id = ?", (accident_id,))
            connection.execute(
                "UPDATE accidents SET upload_status = 'uploaded' WHERE accident_id = ?",
                (accident_id,),
            )

    def mark_upload_failed(
        self,
        accident_id: str,
        error: str,
        retry_after_seconds: int,
    ) -> None:
        next_attempt = datetime.fromtimestamp(
            datetime.now(timezone.utc).timestamp() + retry_after_seconds,
            timezone.utc,
        ).isoformat()
        with self._connection() as connection:
            connection.execute(
                """
                UPDATE outbox
                SET attempts = attempts + 1, next_attempt_at = ?, last_error = ?
                WHERE accident_id = ?
                """,
                (next_attempt, error[:500], accident_id),
            )

    def get_accident(self, accident_id: str) -> dict[str, Any] | None:
        with self._connection() as connection:
            row = connection.execute(
                """
                SELECT accident_id, latitude, longitude, priority, received_at, upload_status
                FROM accidents WHERE accident_id = ?
                """,
                (accident_id,),
            ).fetchone()
        return dict(row) if row is not None else None
