"""Optional links from actual invoices to existing NK calculation positions."""

from .schema_runner import MigrationSession


def apply_schema_v3(connection: MigrationSession) -> None:
    connection.execute("ALTER TABLE cost_bookings ADD COLUMN expense_id INTEGER REFERENCES expense_items(id)")
    connection.execute("CREATE INDEX idx_cost_bookings_expense ON cost_bookings(expense_id)")
