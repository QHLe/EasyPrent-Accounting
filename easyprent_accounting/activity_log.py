"""Audit history for database write actions across HTTP and MCP."""

from __future__ import annotations

from datetime import UTC, datetime
import json
import sqlite3
from typing import Any


SENSITIVE_DETAIL_KEYS = frozenset({
    "password",
    "api_token",
    "api_key",
    "token",
    "secret",
    "content_base64",
    "content_blob",
})

# Maps route/tool action names to (entity_type, German summary label).
ACTION_CATALOG: dict[str, tuple[str, str]] = {
    "create_organization": ("organization", "Organisation erstellt"),
    "create_property": ("property", "Anlage erstellt"),
    "update_property": ("property", "Anlage aktualisiert"),
    "archive_property": ("property", "Anlage archiviert"),
    "restore_property": ("property", "Anlage wiederhergestellt"),
    "delete_property": ("property", "Anlage gelöscht"),
    "create_building": ("building", "Gebäude erstellt"),
    "update_building": ("building", "Gebäude aktualisiert"),
    "archive_building": ("building", "Gebäude archiviert"),
    "restore_building": ("building", "Gebäude wiederhergestellt"),
    "delete_building": ("building", "Gebäude gelöscht"),
    "create_unit": ("unit", "Wohnung erstellt"),
    "update_unit": ("unit", "Wohnung aktualisiert"),
    "archive_unit": ("unit", "Wohnung archiviert"),
    "restore_unit": ("unit", "Wohnung wiederhergestellt"),
    "delete_unit": ("unit", "Wohnung gelöscht"),
    "create_room": ("room", "Zimmer erstellt"),
    "update_room": ("room", "Zimmer aktualisiert"),
    "archive_room": ("room", "Zimmer archiviert"),
    "restore_room": ("room", "Zimmer wiederhergestellt"),
    "delete_room": ("room", "Zimmer gelöscht"),
    "create_tenant": ("tenant", "Mieter erstellt"),
    "update_tenant": ("tenant", "Mieter aktualisiert"),
    "delete_tenant": ("tenant", "Mieter gelöscht"),
    "create_lease": ("lease", "Mietvertrag erstellt"),
    "update_lease": ("lease", "Mietvertrag aktualisiert"),
    "delete_lease": ("lease", "Mietvertrag gelöscht"),
    "create_meter": ("meter", "Zähler erstellt"),
    "update_meter": ("meter", "Zähler aktualisiert"),
    "archive_meter": ("meter", "Zähler archiviert"),
    "restore_meter": ("meter", "Zähler wiederhergestellt"),
    "delete_meter": ("meter", "Zähler gelöscht"),
    "create_reading": ("meter_reading", "Zählerstand erfasst"),
    "create_meter_reading": ("meter_reading", "Zählerstand erfasst"),
    "delete_reading": ("meter_reading", "Zählerstand gelöscht"),
    "create_expense": ("expense", "NK-Kostenposition erstellt"),
    "update_expense": ("expense", "NK-Kostenposition aktualisiert"),
    "archive_expense": ("expense", "NK-Kostenposition archiviert"),
    "restore_expense": ("expense", "NK-Kostenposition wiederhergestellt"),
    "delete_expense": ("expense", "NK-Kostenposition gelöscht"),
    "create_cost_booking": ("cost_booking", "Kostenbuchung erstellt"),
    "update_cost_booking": ("cost_booking", "Kostenbuchung aktualisiert"),
    "complete_invoice_booking_date": ("expense", "Buchungsdatum ergänzt"),
    "create_asset": ("depreciation_asset", "Abschreibungsobjekt erstellt"),
    "create_depreciation_asset": ("depreciation_asset", "Abschreibungsobjekt erstellt"),
    "create_settlement_run": ("settlement_run", "Abrechnungslauf erstellt/geöffnet"),
    "refresh_settlement": ("settlement", "GnuCash-Zahlungen für Abrechnungszeitraum aktualisiert"),
    "refresh_settlement_payments": ("settlement", "GnuCash-Zahlungen für Abrechnungszeitraum aktualisiert"),
    "refresh_run_payments": ("settlement_run", "GnuCash-Zahlungen für Abrechnungslauf aktualisiert"),
    "refresh_settlement_run_payments": ("settlement_run", "GnuCash-Zahlungen für Abrechnungslauf aktualisiert"),
    "consider_all_payments": ("settlement_run", "Alle Zahlungen im Abrechnungslauf berücksichtigt"),
    "consider_all_settlement_payments": ("settlement_run", "Alle Zahlungen im Abrechnungslauf berücksichtigt"),
    "consider_payment": ("settlement_run", "Zahlung im Abrechnungslauf berücksichtigt"),
    "consider_settlement_payment": ("settlement_run", "Zahlung im Abrechnungslauf berücksichtigt"),
    "unassign_payment": ("settlement_run", "Zahlungszuordnung im Abrechnungslauf aufgehoben"),
    "unassign_settlement_payment": ("settlement_run", "Zahlungszuordnung im Abrechnungslauf aufgehoben"),
    "add_documents": ("document", "Dokument(e) verknüpft"),
    "add_linked_documents": ("document", "Dokument(e) verknüpft"),
    "delete_document": ("document", "Dokument gelöscht"),
    "write_application_settings": ("settings", "Allgemeine Einstellungen gespeichert"),
    "update_application_settings": ("settings", "Allgemeine Einstellungen gespeichert"),
    "write_paperless_settings": ("settings", "Paperless-Einstellungen gespeichert"),
    "write_gnucash_settings": ("settings", "GnuCash-Einstellungen gespeichert"),
    "generate_mcp_api_key": ("mcp_settings", "MCP-API-Key erstellt"),
    "revoke_mcp_api_key": ("mcp_settings", "MCP-API-Key widerrufen"),
    "import_application": ("backup", "Datensicherung importiert"),
}


def sanitize_details(details: dict[str, Any] | None) -> dict[str, Any] | None:
    """Strip sensitive credential/binary fields before persisting log metadata."""
    if not details:
        return None
    cleaned: dict[str, Any] = {}
    for key, value in details.items():
        if key.lower() in SENSITIVE_DETAIL_KEYS:
            continue
        if isinstance(value, dict):
            nested = sanitize_details(value)
            if nested is not None:
                cleaned[key] = nested
        elif isinstance(value, list):
            cleaned[key] = [
                sanitize_details(item) if isinstance(item, dict) else item
                for item in value
            ]
        else:
            cleaned[key] = value
    return cleaned or None


def parse_history_limit(limit: int | str | None) -> int | None:
    """Parse optional history limit parameter.

    Supports negative notation such as ``-5`` (the last 5 entries), positive
    integers such as ``5`` (also last 5 entries), or ``None``/empty for all.
    """
    if limit is None:
        return None
    if isinstance(limit, bool):
        raise ValueError("limit must be a non-zero integer such as -5")
    if isinstance(limit, str):
        stripped = limit.strip()
        if stripped == "":
            return None
        try:
            parsed = int(stripped)
        except ValueError as error:
            raise ValueError("limit must be a non-zero integer such as -5") from error
    else:
        parsed = int(limit)

    if parsed == 0:
        raise ValueError("limit must not be 0; omit for all entries or pass e.g. -5")
    return abs(parsed)


def describe_action(action: str, fallback_entity_type: str = "database", fallback_summary: str | None = None) -> tuple[str, str]:
    if action in ACTION_CATALOG:
        return ACTION_CATALOG[action]
    return fallback_entity_type, fallback_summary or action


class ActivityLog:
    """Persist and query timestamped database action logs."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self.connection = connection

    def record(
        self,
        *,
        source: str,
        action: str,
        entity_type: str,
        summary: str,
        entity_id: object = None,
        details: dict[str, Any] | None = None,
        occurred_at: str | None = None,
    ) -> dict[str, Any]:
        timestamp = occurred_at or datetime.now(UTC).replace(microsecond=0).isoformat()
        entity_id_str = None if entity_id is None else str(entity_id)
        safe_details = sanitize_details(details)
        details_json = json.dumps(safe_details, ensure_ascii=False) if safe_details is not None else None
        cursor = self.connection.execute(
            """
            INSERT INTO activity_logs (
                occurred_at, source, action, entity_type, entity_id, summary, details_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (timestamp, source, action, entity_type, entity_id_str, summary, details_json),
        )
        return {
            "id": int(cursor.lastrowid or 0),
            "occurred_at": timestamp,
            "source": source,
            "action": action,
            "entity_type": entity_type,
            "entity_id": entity_id_str,
            "summary": summary,
            "details": safe_details,
        }

    def list_entries(self, limit: int | str | None = None) -> dict[str, Any]:
        count = parse_history_limit(limit)
        total_row = self.connection.execute("SELECT COUNT(*) FROM activity_logs").fetchone()
        total_count = int(total_row[0]) if total_row is not None else 0

        if count is None:
            rows = self.connection.execute(
                """
                SELECT id, occurred_at, source, action, entity_type, entity_id, summary, details_json
                FROM activity_logs
                ORDER BY occurred_at DESC, id DESC
                """
            ).fetchall()
        else:
            rows = self.connection.execute(
                """
                SELECT id, occurred_at, source, action, entity_type, entity_id, summary, details_json
                FROM activity_logs
                ORDER BY occurred_at DESC, id DESC
                LIMIT ?
                """,
                (count,),
            ).fetchall()

        entries = [
            {
                "id": int(row["id"]),
                "occurred_at": str(row["occurred_at"]),
                "source": str(row["source"]),
                "action": str(row["action"]),
                "entity_type": str(row["entity_type"]),
                "entity_id": row["entity_id"],
                "summary": str(row["summary"]),
                "details": json.loads(row["details_json"]) if row["details_json"] else None,
            }
            for row in rows
        ]
        return {
            "entries": entries,
            "total_count": total_count,
            "returned_count": len(entries),
            "limit": None if count is None else -count,
        }
