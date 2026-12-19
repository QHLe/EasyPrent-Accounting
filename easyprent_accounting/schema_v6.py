"""Database action history (activity_logs) table."""

from .schema_runner import MigrationSession


def apply_schema_v6(connection: MigrationSession) -> None:
    connection.execute(
        """
        CREATE TABLE activity_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            occurred_at TEXT NOT NULL,
            source TEXT NOT NULL,
            action TEXT NOT NULL,
            entity_type TEXT NOT NULL,
            entity_id TEXT,
            summary TEXT NOT NULL,
            details_json TEXT
        )
        """
    )
    connection.execute(
        """
        CREATE INDEX idx_activity_logs_occurred_at
        ON activity_logs (occurred_at DESC, id DESC)
        """
    )
