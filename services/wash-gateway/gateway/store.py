import sqlite3
from pathlib import Path


class CommandStore:
    def __init__(self, path: str) -> None:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(path)
        self.connection.execute(
            """
            CREATE TABLE IF NOT EXISTS executed_commands (
                idempotency_key TEXT PRIMARY KEY,
                command_id TEXT NOT NULL,
                executed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        self.connection.commit()

    def was_executed(self, idempotency_key: str) -> bool:
        row = self.connection.execute(
            "SELECT 1 FROM executed_commands WHERE idempotency_key = ?",
            (idempotency_key,),
        ).fetchone()
        return row is not None

    def mark_executed(self, *, idempotency_key: str, command_id: str) -> None:
        self.connection.execute(
            "INSERT OR IGNORE INTO executed_commands(idempotency_key, command_id) VALUES (?, ?)",
            (idempotency_key, command_id),
        )
        self.connection.commit()
