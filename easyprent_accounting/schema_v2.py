"""Actual invoice bookings, separate from NK calculation rules."""

from .schema_runner import MigrationSession


def apply_schema_v2(connection: MigrationSession) -> None:
    connection.execute("""
        CREATE TABLE cost_bookings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            object_type TEXT NOT NULL CHECK (object_type IN ('property', 'building', 'unit', 'room')),
            object_id INTEGER NOT NULL,
            label TEXT NOT NULL,
            booking_date TEXT NOT NULL,
            amount TEXT NOT NULL,
            is_recoverable INTEGER NOT NULL CHECK (is_recoverable IN (0, 1))
        )
    """)
