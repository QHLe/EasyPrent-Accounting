"""MCP API key settings storage."""

from .schema_runner import MigrationSession


def apply_schema_v5(connection: MigrationSession) -> None:
    connection.execute(
        """
        CREATE TABLE mcp_settings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            api_key_hash TEXT NOT NULL,
            api_key_prefix TEXT NOT NULL,
            api_key_last4 TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
