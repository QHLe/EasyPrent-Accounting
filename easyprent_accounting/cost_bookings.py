"""Actual cost bookings and annual totals, independent of NK pricing."""

from __future__ import annotations

from decimal import Decimal
import sqlite3

from .asset_registry import AssetRegistry
from .calculations import quantize_money
from .domain import Date, Money


class CostBookings:
    def __init__(self, connection: sqlite3.Connection) -> None:
        self.connection = connection

    def _require_target(self, object_type: str, object_id: int) -> None:
        if object_type != "property":
            raise ValueError("object_type must be property")
        if AssetRegistry(self.connection).resolve_target(object_type, object_id) is None:
            raise ValueError("target object not found")

    def _normalize(self, payload: dict, booking_id: int | None = None) -> dict:
        self._require_target(payload["object_type"], payload["object_id"])
        label = str(payload["label"]).strip()
        if not label:
            raise ValueError("label is required")
        booking_date = Date.from_isoformat(payload["booking_date"]).isoformat()
        amount = Money(Decimal(str(payload["amount"]))).amount
        if not isinstance(payload["is_recoverable"], bool):
            raise ValueError("is_recoverable must be boolean")
        expense_id = payload.get("expense_id")
        if expense_id is not None:
            expense = self.connection.execute(
                "SELECT charge_type FROM expense_items WHERE id = ?", (expense_id,),
            ).fetchone()
            if expense is None:
                raise ValueError("NK cost position not found")
            if not payload["is_recoverable"]:
                raise ValueError("only recoverable invoices can refer to NK cost positions")
            if expense["charge_type"] == "one_time" and self.connection.execute(
                "SELECT id FROM cost_bookings WHERE expense_id = ? AND id != ?",
                (expense_id, booking_id or 0),
            ).fetchone() is not None:
                raise ValueError("this invoice already has a cost booking")
        return {"object_type": payload["object_type"], "object_id": payload["object_id"],
                "label": label, "booking_date": booking_date,
                "amount": f"{quantize_money(amount):.2f}",
                "is_recoverable": int(payload["is_recoverable"]), "expense_id": expense_id}

    def _get(self, booking_id: int) -> dict:
        row = self.connection.execute("SELECT * FROM cost_bookings WHERE id = ?", (booking_id,)).fetchone()
        if row is None:
            raise ValueError("cost booking not found")
        return dict(row) | {"is_recoverable": bool(row["is_recoverable"])}

    def create(self, payload: dict) -> dict:
        values = self._normalize(payload)
        cursor = self.connection.execute(
            """INSERT INTO cost_bookings
               (object_type, object_id, label, booking_date, amount, is_recoverable, expense_id)
               VALUES (:object_type, :object_id, :label, :booking_date, :amount, :is_recoverable, :expense_id)""",
            values,
        )
        return self._get(cursor.lastrowid)

    def update(self, booking_id: int, payload: dict) -> dict:
        self._get(booking_id)
        values = self._normalize(payload, booking_id) | {"id": booking_id}
        self.connection.execute(
            """UPDATE cost_bookings SET object_type = :object_type, object_id = :object_id,
               label = :label, booking_date = :booking_date, amount = :amount,
               is_recoverable = :is_recoverable, expense_id = :expense_id WHERE id = :id""", values,
        )
        return self._get(booking_id)

    def list_bookings(self) -> list[dict]:
        return [
            dict(row) | {"is_recoverable": bool(row["is_recoverable"])}
            for row in self.connection.execute("SELECT * FROM cost_bookings ORDER BY id")
        ]

    def validate_bookings(self) -> None:
        """Apply the same booking rules after a complete backup import."""
        for booking in self.list_bookings():
            self._normalize(booking, booking["id"])

    def for_year(self, year: int, object_type: str, object_id: int) -> dict:
        self._require_target(object_type, object_id)
        positions = []
        for row in self.list_bookings():
            if (row["object_type"], row["object_id"]) == (object_type, object_id):
                positions.append({key: value for key, value in row.items() if key != "id"}
                                 | {"source": "booking", "source_id": row["id"]})
        for row in self.connection.execute(
            """SELECT id, object_type, object_id, label, booking_date, amount
               FROM expense_items WHERE charge_type = 'one_time'
               AND booking_date IS NOT NULL AND is_archived = 0
               AND NOT EXISTS (SELECT 1 FROM cost_bookings WHERE expense_id = expense_items.id)
               AND object_type = ? AND object_id = ?""", (object_type, object_id),
        ):
            positions.append(dict(row) | {"source": "expense", "source_id": row["id"],
                                          "is_recoverable": True})
            del positions[-1]["id"]
        positions = [row for row in positions if Date.from_isoformat(row["booking_date"]).value.year == year]
        positions.sort(key=lambda row: (row["booking_date"], row["source"], row["source_id"]), reverse=True)
        for row in positions:
            row["amount"] = f"{quantize_money(Decimal(str(row['amount']))):.2f}"
        totals = {
            recoverable: sum((Decimal(row["amount"]) for row in positions
                              if row["is_recoverable"] == recoverable), Decimal("0"))
            for recoverable in (True, False)
        }
        return {"year": year, "object_type": object_type, "object_id": object_id,
                "recoverable_total": f"{quantize_money(totals[True]):.2f}",
                "non_recoverable_total": f"{quantize_money(totals[False]):.2f}",
                "positions": positions}
