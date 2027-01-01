"""MCP server exposing EasyPrent Accounting domain queries and safe write operations.

Supports both local stdio transport (``easyprent-accounting mcp``) and Streamable
HTTP mounted at ``/mcp`` inside the FastAPI ASGI application via ``mcp>=2``
(``MCPServer``). Destructive delete operations (``delete_*``) and backup import
are intentionally excluded.

For Management Suite integration, ``register_mcp_tools`` (and
``RealEstateSuiteModule.register_mcp_tools``) registers all EasyPrent domain
tools on a shared Suite Host ``MCPServer`` bound to ``SuiteContext``
(``LedgerPort`` and ``ArchivePort``).
"""

from __future__ import annotations

import argparse
from collections.abc import Callable
from datetime import date, datetime
from decimal import Decimal
import functools
import inspect
import json
import logging
import math
import os
from pathlib import Path
import sqlite3
import sys
from typing import Any, Literal, TypeVar

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from starlette.applications import Starlette
from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.routing import BaseRoute, Route
from starlette.types import ASGIApp, Receive, Scope, Send
import uvicorn

from .activity_log import ActivityLog, describe_action
from .asset_registry import AssetRegistry, ObjectType
from .config import AppConfig, load_config
from .cost_bookings import CostBookings
from .dashboard import Dashboard
from .db import get_connection
from .depreciation import Depreciation
from .domain import Date
from .expenses import Expenses
from .integrations.gnucash import GnuCashReader
from .integrations.paperless import PaperlessAdapter, UrllibPaperlessAdapter
from .linked_documents import DocumentOwner, LinkedDocuments
from .metering import Metering
from .runtime_schema import prepare_database
from .settings import (
    get_application_settings as read_application_settings,
    update_application_settings as write_application_settings,
    verify_mcp_api_key,
)
from .settlement_runs import (
    consider_all_settlement_payments as run_consider_all_settlement_payments,
    create_or_open_settlement_run,
    find_settlement_run_id,
    get_settlement_run_overview as read_settlement_run_overview,
    import_gnucash_payments_for_period,
    refresh_settlement_run_payments as run_refresh_settlement_run_payments,
    set_settlement_payment_considered,
)
from .settlements import Settlements
from .tenancy import Tenancy


DEFAULT_MCP_HOST = "127.0.0.1"
DEFAULT_MCP_PORT = 8021
DEFAULT_STREAMABLE_HTTP_PATH = "/mcp"

ChargeType = Literal["one_time", "total", "monthly", "quarterly", "yearly", "consumption"]
OrganizationType = Literal["private", "property_management"]
DecimalInput = str | int | float

logger = logging.getLogger(__name__)

_READ_ONLY = ToolAnnotations(
    read_only_hint=True,
    destructive_hint=False,
    idempotent_hint=True,
    open_world_hint=False,
)
_CREATE = ToolAnnotations(
    read_only_hint=False,
    destructive_hint=False,
    idempotent_hint=False,
    open_world_hint=False,
)
_UPDATE = ToolAnnotations(
    read_only_hint=False,
    destructive_hint=False,
    idempotent_hint=True,
    open_world_hint=False,
)

SERVER_INSTRUCTIONS = """\
EasyPrent Accounting verwaltet Mietimmobilien, Mieter/Mietverträge, Zähler,
Nebenkostenabrechnungen, Jahreskosten (Kostenbuchungen) und lineare Abschreibungen (AfA).

Fachliche Konventionen:
- Vier Objektebenen: property (Anlage), building (Gebäude), unit (Wohnung), room (Zimmer).
- Geldbeträge und Dezimalwerte werden als Dezimalstrings übergeben und zurückgegeben (z. B. "1250.00").
- Datumsangaben verwenden ISO 8601 (YYYY-MM-DD).
- Kostenbuchung (create_cost_booking) erfasst tatsächliche Rechnungen nach Buchungsjahr
  (umlagefähig oder nicht umlagefähig) und erzeugt keine neue NK-Kostenposition.
- NK-Kostenposition (create_expense) erfasst abrechnungsrelevante Nebenkosten
  (einmalig, wiederkehrende Kostenregel oder verbrauchsabhängig).
- Abschreibungsobjekt (create_depreciation_asset) berechnet lineare, monatsgenaue AfA;
  die Anschaffungskosten werden nicht zusätzlich als Kostenbuchung angelegt.
- Alle fachlichen Lese- und Schreiboperationen inkl. Archivieren/Wiederherstellen,
  Abrechnungsläufen, Zahlungszuordnung und Beleg-Upload sind verfügbar.
- Destruktive Löschoperationen (delete_*) und Backup-Import sind über MCP nicht freigegeben.
"""

_Result = TypeVar("_Result")


def _to_jsonable(value: Any) -> Any:
    """Convert domain return values (including Decimal and date) to JSON-safe structures."""
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(key): _to_jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_to_jsonable(item) for item in value]
    return value


def _compact_payload(values: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in values.items() if value is not None}


def _require_positive_id(value: int, name: str) -> int:
    if isinstance(value, bool) or value <= 0:
        raise ValueError(f"{name} must be a positive integer")
    return value


def _normalize_decimal_input(value: DecimalInput, field_name: str) -> str:
    """Accept decimal strings (including German decimal comma) as well as int/float."""
    if isinstance(value, bool):
        raise ValueError(f"{field_name} must be numeric")
    if isinstance(value, (int, float)):
        if isinstance(value, float) and not math.isfinite(value):
            raise ValueError(f"{field_name} must be finite")
        return str(value)
    text = value.strip()
    if "," in text and "." not in text:
        text = text.replace(",", ".")
    return text


def _normalize_optional_decimal_input(value: DecimalInput | None, field_name: str) -> str | None:
    if value is None:
        return None
    return _normalize_decimal_input(value, field_name)


def _infer_entity_id(result: Any) -> Any:
    if isinstance(result, tuple) and result and isinstance(result[0], dict):
        return _infer_entity_id(result[0])
    if not isinstance(result, dict):
        return None
    for key in ("id", "expense_id"):
        if result.get(key) is not None:
            return result[key]
    for nested_key in ("run", "overview"):
        nested = result.get(nested_key)
        if isinstance(nested, dict):
            found = _infer_entity_id(nested)
            if found is not None:
                return found
    return None


def register_mcp_tools(
    mcp: MCPServer,
    config: AppConfig,
    *,
    gnucash_reader: GnuCashReader | None = None,
    paperless: PaperlessAdapter | None = None,
    include_resources: bool = True,
    tool_name_prefix: str = "",
) -> None:
    """Register all EasyPrent Accounting domain MCP tools and optional resources on an MCPServer.

    Reusable by both ``create_mcp_server`` (standalone) and
    ``RealEstateSuiteModule.register_mcp_tools`` (Management Suite Host unified
    ``/mcp`` server using ``SuiteContext``'s ``LedgerPort`` and ``ArchivePort``).

    Args:
        mcp: Target ``mcp.server.mcpserver.MCPServer`` instance.
        config: ``AppConfig`` identifying the EasyPrent SQLite database.
        gnucash_reader: Optional ``GnuCashReader`` (e.g. ``SuiteLedgerReader``).
        paperless: Optional ``PaperlessAdapter`` (e.g. ``SuiteArchiveAdapter``).
        include_resources: When True, also register the read-only ``easyprent://*`` JSON resources.
        tool_name_prefix: Optional prefix prepended to registered tool names to avoid
            collisions when multiple Suite modules share a single ``MCPServer``.
    """

    paperless_adapter = paperless or UrllibPaperlessAdapter()

    def register_tool(
        *,
        annotations: ToolAnnotations,
        description: str,
    ) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        def decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
            @functools.wraps(fn)
            def wrapped(*args: Any, **kwargs: Any) -> Any:
                try:
                    return fn(*args, **kwargs)
                except ValueError as exc:
                    raise ToolError(str(exc)) from exc

            return mcp.tool(
                name=f"{tool_name_prefix}{fn.__name__}" if tool_name_prefix else None,
                annotations=annotations,
                description=description,
            )(wrapped)

        return decorator

    def run_read(operation: Callable[[sqlite3.Connection], _Result]) -> _Result:
        connection = get_connection(config.db_path, check_same_thread=False)
        try:
            return operation(connection)
        finally:
            connection.close()

    def run_write(
        operation: Callable[[sqlite3.Connection], _Result],
        *,
        action: str | None = None,
        entity_id: Any = None,
        details: dict[str, Any] | None = None,
    ) -> _Result:
        resolved_action = action
        if resolved_action is None:
            caller = inspect.currentframe()
            parent = caller.f_back if caller is not None else None
            resolved_action = parent.f_code.co_name if parent is not None else "mcp_write"
        connection = get_connection(config.db_path, check_same_thread=False)
        try:
            connection.execute("BEGIN")
            try:
                result = operation(connection)
                entity_type, summary = describe_action(resolved_action)
                resolved_entity_id = entity_id if entity_id is not None else _infer_entity_id(result)
                ActivityLog(connection).record(
                    source="mcp",
                    action=resolved_action,
                    entity_type=entity_type,
                    entity_id=resolved_entity_id,
                    summary=summary,
                    details=details,
                )
                connection.commit()
                logger.info("MCP write tool %s succeeded (entity_id=%s)", resolved_action, resolved_entity_id)
                return result
            except BaseException as exc:
                connection.rollback()
                logger.warning("MCP write tool %s failed: %s", resolved_action, exc)
                raise
        finally:
            connection.close()

    # ------------------------------------------------------------------
    # Dashboard & Settings (Read-only)
    # ------------------------------------------------------------------

    @register_tool(
        annotations=_READ_ONLY,
        description="Get aggregate counts across all EasyPrent entities and organization user roles.",
    )
    def get_dashboard_summary() -> dict[str, Any]:
        return _to_jsonable(run_read(lambda conn: Dashboard(conn).summary()))

    @register_tool(
        annotations=_READ_ONLY,
        description=(
            "Get the timestamped database action history/log (database write actions only). "
            "Pass limit=-5 (or '-5' or 5) for the last 5 entries; omit limit to return all entries."
        ),
    )
    def get_activity_log(limit: int | str | None = None) -> dict[str, Any]:
        return _to_jsonable(run_read(lambda conn: ActivityLog(conn).list_entries(limit)))

    @register_tool(
        annotations=_READ_ONLY,
        description="Read non-secret application settings (sender address and UI preferences).",
    )
    def get_application_settings() -> dict[str, Any]:
        return _to_jsonable(run_read(read_application_settings))

    @register_tool(
        annotations=_UPDATE,
        description="Update non-secret application settings (sender name/address and show_delete_actions).",
    )
    def update_application_settings(
        show_delete_actions: bool,
        sender_name: str | None = None,
        sender_street: str | None = None,
        sender_city: str | None = None,
    ) -> dict[str, Any]:
        payload = _compact_payload(
            {
                "show_delete_actions": show_delete_actions,
                "sender_name": sender_name,
                "sender_street": sender_street,
                "sender_city": sender_city,
            }
        )
        return _to_jsonable(run_write(lambda conn: write_application_settings(conn, payload)))

    # ------------------------------------------------------------------
    # Asset Registry (Anlagen, Gebäude, Wohnungen, Zimmer)
    # ------------------------------------------------------------------

    @register_tool(
        annotations=_READ_ONLY,
        description="List all organizations, properties (Anlagen), buildings (Gebäude), units (Wohnungen), and rooms (Zimmer).",
    )
    def list_assets() -> dict[str, Any]:
        return _to_jsonable(run_read(lambda conn: AssetRegistry(conn).list_assets()))

    @register_tool(
        annotations=_CREATE,
        description="Create an organization ('private' or 'property_management').",
    )
    def create_organization(
        name: str,
        organization_type: OrganizationType,
    ) -> dict[str, Any]:
        payload = {"name": name, "organization_type": organization_type}
        return _to_jsonable(run_write(lambda conn: AssetRegistry(conn).create_organization(payload)))

    @register_tool(
        annotations=_CREATE,
        description="Create a property (Anlage) within an organization.",
    )
    def create_property(
        organization_id: int,
        name: str,
        street: str,
        city: str,
        postal_code: str,
    ) -> dict[str, Any]:
        _require_positive_id(organization_id, "organization_id")
        payload = {
            "organization_id": organization_id,
            "name": name,
            "street": street,
            "city": city,
            "postal_code": postal_code,
        }
        return _to_jsonable(run_write(lambda conn: AssetRegistry(conn).create_property(payload)))

    @register_tool(
        annotations=_UPDATE,
        description="Update an existing property (Anlage).",
    )
    def update_property(
        property_id: int,
        organization_id: int,
        name: str,
        street: str,
        city: str,
        postal_code: str,
    ) -> dict[str, Any]:
        _require_positive_id(property_id, "property_id")
        _require_positive_id(organization_id, "organization_id")
        payload = {
            "organization_id": organization_id,
            "name": name,
            "street": street,
            "city": city,
            "postal_code": postal_code,
        }
        return _to_jsonable(
            run_write(lambda conn: AssetRegistry(conn).update_property(property_id, payload))
        )

    @register_tool(
        annotations=_CREATE,
        description="Create a building (Gebäude), optionally linked to a property.",
    )
    def create_building(
        name: str,
        street: str,
        city: str,
        postal_code: str,
        property_id: int | None = None,
        year_built: int | None = None,
    ) -> dict[str, Any]:
        if property_id is not None:
            _require_positive_id(property_id, "property_id")
        payload = {
            "property_id": property_id,
            "name": name,
            "year_built": year_built,
            "street": street,
            "city": city,
            "postal_code": postal_code,
        }
        return _to_jsonable(run_write(lambda conn: AssetRegistry(conn).create_building(payload)))

    @register_tool(
        annotations=_UPDATE,
        description="Update an existing building (Gebäude).",
    )
    def update_building(
        building_id: int,
        name: str,
        street: str,
        city: str,
        postal_code: str,
        property_id: int | None = None,
        year_built: int | None = None,
    ) -> dict[str, Any]:
        _require_positive_id(building_id, "building_id")
        if property_id is not None:
            _require_positive_id(property_id, "property_id")
        payload = {
            "property_id": property_id,
            "name": name,
            "year_built": year_built,
            "street": street,
            "city": city,
            "postal_code": postal_code,
        }
        return _to_jsonable(
            run_write(lambda conn: AssetRegistry(conn).update_building(building_id, payload))
        )

    @register_tool(
        annotations=_CREATE,
        description=(
            "Create a rental unit (Wohnung). mea_percent is the Miteigentumsanteil percentage (0-100). "
            "If building_id is omitted (standalone unit), street, city, and postal_code are required."
        ),
    )
    def create_unit(
        label: str,
        area_sqm: DecimalInput,
        mea_percent: DecimalInput,
        room_count: int,
        building_id: int | None = None,
        street: str | None = None,
        city: str | None = None,
        postal_code: str | None = None,
    ) -> dict[str, Any]:
        if building_id is not None:
            _require_positive_id(building_id, "building_id")
        elif not all((street, city, postal_code)):
            raise ValueError("street, city and postal_code are required without building_id")
        payload = _compact_payload(
            {
                "building_id": building_id,
                "label": label,
                "area_sqm": _normalize_decimal_input(area_sqm, "area_sqm"),
                "mea_percent": _normalize_decimal_input(mea_percent, "mea_percent"),
                "room_count": room_count,
                "street": street,
                "city": city,
                "postal_code": postal_code,
            }
        )
        return _to_jsonable(run_write(lambda conn: AssetRegistry(conn).create_unit(payload)))

    @register_tool(
        annotations=_UPDATE,
        description=(
            "Update an existing rental unit (Wohnung). mea_percent is the Miteigentumsanteil percentage (0-100). "
            "If building_id is omitted (standalone unit), street, city, and postal_code are required."
        ),
    )
    def update_unit(
        unit_id: int,
        label: str,
        area_sqm: DecimalInput,
        mea_percent: DecimalInput,
        room_count: int,
        building_id: int | None = None,
        street: str | None = None,
        city: str | None = None,
        postal_code: str | None = None,
    ) -> dict[str, Any]:
        _require_positive_id(unit_id, "unit_id")
        if building_id is not None:
            _require_positive_id(building_id, "building_id")
        elif not all((street, city, postal_code)):
            raise ValueError("street, city and postal_code are required without building_id")
        payload = _compact_payload(
            {
                "building_id": building_id,
                "label": label,
                "area_sqm": _normalize_decimal_input(area_sqm, "area_sqm"),
                "mea_percent": _normalize_decimal_input(mea_percent, "mea_percent"),
                "room_count": room_count,
                "street": street,
                "city": city,
                "postal_code": postal_code,
            }
        )
        return _to_jsonable(
            run_write(lambda conn: AssetRegistry(conn).update_unit(unit_id, payload))
        )

    @register_tool(
        annotations=_CREATE,
        description="Create a room (Zimmer) inside a rental unit.",
    )
    def create_room(
        unit_id: int,
        label: str,
        area_sqm: DecimalInput | None = None,
        area_share_percent: DecimalInput | None = None,
    ) -> dict[str, Any]:
        _require_positive_id(unit_id, "unit_id")
        payload = _compact_payload(
            {
                "unit_id": unit_id,
                "label": label,
                "area_sqm": _normalize_optional_decimal_input(area_sqm, "area_sqm"),
                "area_share_percent": _normalize_optional_decimal_input(
                    area_share_percent, "area_share_percent"
                ),
            }
        )
        return _to_jsonable(run_write(lambda conn: AssetRegistry(conn).create_room(payload)))

    @register_tool(
        annotations=_UPDATE,
        description="Update an existing room (Zimmer).",
    )
    def update_room(
        room_id: int,
        unit_id: int,
        label: str,
        area_sqm: DecimalInput | None = None,
        area_share_percent: DecimalInput | None = None,
    ) -> dict[str, Any]:
        _require_positive_id(room_id, "room_id")
        _require_positive_id(unit_id, "unit_id")
        payload = _compact_payload(
            {
                "unit_id": unit_id,
                "label": label,
                "area_sqm": _normalize_optional_decimal_input(area_sqm, "area_sqm"),
                "area_share_percent": _normalize_optional_decimal_input(
                    area_share_percent, "area_share_percent"
                ),
            }
        )
        return _to_jsonable(
            run_write(lambda conn: AssetRegistry(conn).update_room(room_id, payload))
        )

    @register_tool(
        annotations=_UPDATE,
        description="Archive a property (Anlage). Reversible via restore_property.",
    )
    def archive_property(property_id: int) -> dict[str, Any]:
        _require_positive_id(property_id, "property_id")
        return _to_jsonable(run_write(lambda conn: AssetRegistry(conn).archive_property(property_id)))

    @register_tool(
        annotations=_UPDATE,
        description="Restore an archived property (Anlage).",
    )
    def restore_property(property_id: int) -> dict[str, Any]:
        _require_positive_id(property_id, "property_id")
        return _to_jsonable(run_write(lambda conn: AssetRegistry(conn).restore_property(property_id)))

    @register_tool(
        annotations=_UPDATE,
        description="Archive a building (Gebäude). Reversible via restore_building.",
    )
    def archive_building(building_id: int) -> dict[str, Any]:
        _require_positive_id(building_id, "building_id")
        return _to_jsonable(run_write(lambda conn: AssetRegistry(conn).archive_building(building_id)))

    @register_tool(
        annotations=_UPDATE,
        description="Restore an archived building (Gebäude).",
    )
    def restore_building(building_id: int) -> dict[str, Any]:
        _require_positive_id(building_id, "building_id")
        return _to_jsonable(run_write(lambda conn: AssetRegistry(conn).restore_building(building_id)))

    @register_tool(
        annotations=_UPDATE,
        description="Archive a rental unit (Wohnung). Reversible via restore_unit.",
    )
    def archive_unit(unit_id: int) -> dict[str, Any]:
        _require_positive_id(unit_id, "unit_id")
        return _to_jsonable(run_write(lambda conn: AssetRegistry(conn).archive_unit(unit_id)))

    @register_tool(
        annotations=_UPDATE,
        description="Restore an archived rental unit (Wohnung).",
    )
    def restore_unit(unit_id: int) -> dict[str, Any]:
        _require_positive_id(unit_id, "unit_id")
        return _to_jsonable(run_write(lambda conn: AssetRegistry(conn).restore_unit(unit_id)))

    @register_tool(
        annotations=_UPDATE,
        description="Archive a room (Zimmer). Reversible via restore_room.",
    )
    def archive_room(room_id: int) -> dict[str, Any]:
        _require_positive_id(room_id, "room_id")
        return _to_jsonable(run_write(lambda conn: AssetRegistry(conn).archive_room(room_id)))

    @register_tool(
        annotations=_UPDATE,
        description="Restore an archived room (Zimmer).",
    )
    def restore_room(room_id: int) -> dict[str, Any]:
        _require_positive_id(room_id, "room_id")
        return _to_jsonable(run_write(lambda conn: AssetRegistry(conn).restore_room(room_id)))

    # ------------------------------------------------------------------
    # Tenancy (Mieter und Mietverträge)
    # ------------------------------------------------------------------

    @register_tool(
        annotations=_READ_ONLY,
        description="List all tenants (Mieter) and leases (Mietverträge).",
    )
    def list_tenancy() -> dict[str, Any]:
        return _to_jsonable(run_read(lambda conn: Tenancy(conn).list_tenancy()))

    @register_tool(
        annotations=_CREATE,
        description="Create a tenant (Mieter) with optional contact details and alternate billing address.",
    )
    def create_tenant(
        full_name: str,
        email: str | None = None,
        phone: str | None = None,
        alternate_street: str | None = None,
        alternate_postal_code: str | None = None,
        alternate_city: str | None = None,
    ) -> dict[str, Any]:
        payload = {
            "full_name": full_name,
            "email": email,
            "phone": phone,
            "alternate_street": alternate_street,
            "alternate_postal_code": alternate_postal_code,
            "alternate_city": alternate_city,
        }
        return _to_jsonable(run_write(lambda conn: Tenancy(conn).create_tenant(payload)))

    @register_tool(
        annotations=_UPDATE,
        description="Update an existing tenant (Mieter).",
    )
    def update_tenant(
        tenant_id: int,
        full_name: str,
        email: str | None = None,
        phone: str | None = None,
        alternate_street: str | None = None,
        alternate_postal_code: str | None = None,
        alternate_city: str | None = None,
    ) -> dict[str, Any]:
        _require_positive_id(tenant_id, "tenant_id")
        payload = {
            "full_name": full_name,
            "email": email,
            "phone": phone,
            "alternate_street": alternate_street,
            "alternate_postal_code": alternate_postal_code,
            "alternate_city": alternate_city,
        }
        return _to_jsonable(run_write(lambda conn: Tenancy(conn).update_tenant(tenant_id, payload)))

    @register_tool(
        annotations=_CREATE,
        description=(
            "Create a lease (Mietvertrag) for a unit or room. Monetary fields are decimal strings "
            "and dates use YYYY-MM-DD."
        ),
    )
    def create_lease(
        tenant_id: int,
        rent_cold: DecimalInput,
        additional_charges_advance: DecimalInput,
        occupant_count: int,
        start_date: str,
        unit_id: int | None = None,
        room_id: int | None = None,
        end_date: str | None = None,
        status: str = "active",
        gnucash_nk_account_guid: str | None = None,
        gnucash_nk_account_name: str | None = None,
    ) -> dict[str, Any]:
        _require_positive_id(tenant_id, "tenant_id")
        if unit_id is not None:
            _require_positive_id(unit_id, "unit_id")
        if room_id is not None:
            _require_positive_id(room_id, "room_id")
        payload = {
            "tenant_id": tenant_id,
            "unit_id": unit_id,
            "room_id": room_id,
            "rent_cold": _normalize_decimal_input(rent_cold, "rent_cold"),
            "additional_charges_advance": _normalize_decimal_input(
                additional_charges_advance, "additional_charges_advance"
            ),
            "occupant_count": occupant_count,
            "start_date": Date.from_isoformat(start_date).isoformat(),
            "end_date": Date.from_isoformat(end_date).isoformat() if end_date is not None else None,
            "status": status,
            "gnucash_nk_account_guid": gnucash_nk_account_guid,
            "gnucash_nk_account_name": gnucash_nk_account_name,
        }
        return _to_jsonable(run_write(lambda conn: Tenancy(conn).create_lease(payload)))

    @register_tool(
        annotations=_UPDATE,
        description="Update an existing lease (Mietvertrag).",
    )
    def update_lease(
        lease_id: int,
        tenant_id: int,
        rent_cold: DecimalInput,
        additional_charges_advance: DecimalInput,
        occupant_count: int,
        start_date: str,
        unit_id: int | None = None,
        room_id: int | None = None,
        end_date: str | None = None,
        status: str = "active",
        gnucash_nk_account_guid: str | None = None,
        gnucash_nk_account_name: str | None = None,
    ) -> dict[str, Any]:
        _require_positive_id(lease_id, "lease_id")
        _require_positive_id(tenant_id, "tenant_id")
        if unit_id is not None:
            _require_positive_id(unit_id, "unit_id")
        if room_id is not None:
            _require_positive_id(room_id, "room_id")
        payload = {
            "tenant_id": tenant_id,
            "unit_id": unit_id,
            "room_id": room_id,
            "rent_cold": _normalize_decimal_input(rent_cold, "rent_cold"),
            "additional_charges_advance": _normalize_decimal_input(
                additional_charges_advance, "additional_charges_advance"
            ),
            "occupant_count": occupant_count,
            "start_date": Date.from_isoformat(start_date).isoformat(),
            "end_date": Date.from_isoformat(end_date).isoformat() if end_date is not None else None,
            "status": status,
            "gnucash_nk_account_guid": gnucash_nk_account_guid,
            "gnucash_nk_account_name": gnucash_nk_account_name,
        }
        return _to_jsonable(run_write(lambda conn: Tenancy(conn).update_lease(lease_id, payload)))

    # ------------------------------------------------------------------
    # Metering (Zähler und Messwerte)
    # ------------------------------------------------------------------

    @register_tool(
        annotations=_READ_ONLY,
        description="List all meters (Zähler) and recorded meter readings (Zählerstände).",
    )
    def list_metering() -> dict[str, Any]:
        return _to_jsonable(run_read(lambda conn: Metering(conn).list_meters()))

    @register_tool(
        annotations=_READ_ONLY,
        description="Calculate interpolated meter consumption for a date range (YYYY-MM-DD, inclusive).",
    )
    def get_meter_consumption(meter_id: int, start: str, end: str) -> dict[str, Any]:
        _require_positive_id(meter_id, "meter_id")
        start_date = Date.from_isoformat(start)
        end_date = Date.from_isoformat(end)
        if end_date < start_date:
            raise ValueError("end must be after or equal to start")
        quantity = run_read(
            lambda conn: Metering(conn).consumption_for_period(
                meter_id, start_date.isoformat(), end_date.isoformat()
            )
        )
        return {
            "meter_id": meter_id,
            "start": start_date.isoformat(),
            "end": end_date.isoformat(),
            "quantity": None if quantity is None else str(quantity),
        }

    @register_tool(
        annotations=_CREATE,
        description="Create a meter (Zähler) attached to a property, building, unit, or room.",
    )
    def create_meter(
        object_type: ObjectType,
        object_id: int,
        label: str,
        unit: str,
        meter_type: str | None = None,
        serial_number: str | None = None,
    ) -> dict[str, Any]:
        _require_positive_id(object_id, "object_id")
        payload = _compact_payload(
            {
                "object_type": object_type,
                "object_id": object_id,
                "label": label,
                "unit": unit,
                "meter_type": meter_type,
                "serial_number": serial_number,
            }
        )
        return _to_jsonable(run_write(lambda conn: Metering(conn).create_meter(payload)))

    @register_tool(
        annotations=_UPDATE,
        description="Update an existing meter (Zähler).",
    )
    def update_meter(
        meter_id: int,
        object_type: ObjectType,
        object_id: int,
        label: str,
        unit: str,
        meter_type: str | None = None,
        serial_number: str | None = None,
    ) -> dict[str, Any]:
        _require_positive_id(meter_id, "meter_id")
        _require_positive_id(object_id, "object_id")
        payload = _compact_payload(
            {
                "object_type": object_type,
                "object_id": object_id,
                "label": label,
                "unit": unit,
                "meter_type": meter_type,
                "serial_number": serial_number,
            }
        )
        return _to_jsonable(
            run_write(lambda conn: Metering(conn).update_meter(meter_id, payload))
        )

    @register_tool(
        annotations=_CREATE,
        description="Record a meter reading (Zählerstand) for a meter on an ISO date (YYYY-MM-DD).",
    )
    def create_meter_reading(
        meter_id: int,
        reading_date: str,
        reading_value: DecimalInput,
    ) -> dict[str, Any]:
        _require_positive_id(meter_id, "meter_id")
        payload = {
            "meter_id": meter_id,
            "reading_date": Date.from_isoformat(reading_date).isoformat(),
            "reading_value": _normalize_decimal_input(reading_value, "reading_value"),
        }
        return _to_jsonable(run_write(lambda conn: Metering(conn).create_reading(payload)))

    @register_tool(
        annotations=_UPDATE,
        description="Archive a meter (Zähler). Reversible via restore_meter.",
    )
    def archive_meter(meter_id: int) -> dict[str, Any]:
        _require_positive_id(meter_id, "meter_id")
        return _to_jsonable(run_write(lambda conn: Metering(conn).archive_meter(meter_id)))

    @register_tool(
        annotations=_UPDATE,
        description="Restore an archived meter (Zähler).",
    )
    def restore_meter(meter_id: int) -> dict[str, Any]:
        _require_positive_id(meter_id, "meter_id")
        return _to_jsonable(run_write(lambda conn: Metering(conn).restore_meter(meter_id)))

    # ------------------------------------------------------------------
    # Expenses (NK-Kostenpositionen)
    # ------------------------------------------------------------------

    @register_tool(
        annotations=_READ_ONLY,
        description="List all NK expense positions (NK-Kostenpositionen) and expense categories.",
    )
    def list_expenses() -> dict[str, Any]:
        return _to_jsonable(run_read(lambda conn: Expenses(conn).list_expenses()))

    @register_tool(
        annotations=_READ_ONLY,
        description=(
            "Calculate monthly and yearly NK expense development for a calendar year, "
            "optionally filtered to a single object_type + object_id."
        ),
    )
    def get_expense_development(
        year: int,
        object_type: ObjectType | None = None,
        object_id: int | None = None,
    ) -> dict[str, Any]:
        if year < 1900 or year > 9998:
            raise ValueError("year must be between 1900 and 9998")
        if (object_type is None) != (object_id is None):
            raise ValueError("object_type and object_id must be provided together")
        if object_id is not None:
            _require_positive_id(object_id, "object_id")
        return _to_jsonable(
            run_read(lambda conn: Expenses(conn).development_for_year(year, object_type, object_id))
        )

    @register_tool(
        annotations=_CREATE,
        description=(
            "Create an NK expense position (NK-Kostenposition) for Nebenkostenabrechnung. "
            "charge_type can be 'one_time', 'monthly', 'quarterly', 'yearly', or 'consumption'."
        ),
    )
    def create_expense(
        object_type: ObjectType,
        object_id: int,
        expense_category: str,
        allocation_method: str,
        charge_type: ChargeType,
        amount: DecimalInput,
        beneficiary_name: str | None = None,
        label: str | None = None,
        booking_date: str | None = None,
        period_start: str | None = None,
        period_end: str | None = None,
        meter_id: int | None = None,
        consumption_unit: str | None = None,
        consumption_value: DecimalInput | None = None,
        conversion_factor: DecimalInput | None = None,
    ) -> dict[str, Any]:
        _require_positive_id(object_id, "object_id")
        if meter_id is not None:
            _require_positive_id(meter_id, "meter_id")
        payload = _compact_payload(
            {
                "object_type": object_type,
                "object_id": object_id,
                "expense_category": expense_category,
                "beneficiary_name": beneficiary_name,
                "label": label,
                "allocation_method": allocation_method,
                "charge_type": charge_type,
                "amount": _normalize_decimal_input(amount, "amount"),
                "booking_date": Date.from_isoformat(booking_date).isoformat() if booking_date else None,
                "period_start": Date.from_isoformat(period_start).isoformat() if period_start else None,
                "period_end": Date.from_isoformat(period_end).isoformat() if period_end else None,
                "meter_id": meter_id,
                "consumption_unit": consumption_unit,
                "consumption_value": _normalize_optional_decimal_input(
                    consumption_value, "consumption_value"
                ),
                "conversion_factor": _normalize_optional_decimal_input(
                    conversion_factor, "conversion_factor"
                ),
            }
        )
        return _to_jsonable(run_write(lambda conn: Expenses(conn).create(payload)))

    @register_tool(
        annotations=_UPDATE,
        description="Update an existing NK expense position (NK-Kostenposition).",
    )
    def update_expense(
        expense_id: int,
        object_type: ObjectType,
        object_id: int,
        expense_category: str,
        allocation_method: str,
        charge_type: ChargeType,
        amount: DecimalInput,
        beneficiary_name: str | None = None,
        label: str | None = None,
        booking_date: str | None = None,
        period_start: str | None = None,
        period_end: str | None = None,
        meter_id: int | None = None,
        consumption_unit: str | None = None,
        consumption_value: DecimalInput | None = None,
        conversion_factor: DecimalInput | None = None,
    ) -> dict[str, Any]:
        _require_positive_id(expense_id, "expense_id")
        _require_positive_id(object_id, "object_id")
        if meter_id is not None:
            _require_positive_id(meter_id, "meter_id")
        payload = _compact_payload(
            {
                "object_type": object_type,
                "object_id": object_id,
                "expense_category": expense_category,
                "beneficiary_name": beneficiary_name,
                "label": label,
                "allocation_method": allocation_method,
                "charge_type": charge_type,
                "amount": _normalize_decimal_input(amount, "amount"),
                "booking_date": Date.from_isoformat(booking_date).isoformat() if booking_date else None,
                "period_start": Date.from_isoformat(period_start).isoformat() if period_start else None,
                "period_end": Date.from_isoformat(period_end).isoformat() if period_end else None,
                "meter_id": meter_id,
                "consumption_unit": consumption_unit,
                "consumption_value": _normalize_optional_decimal_input(
                    consumption_value, "consumption_value"
                ),
                "conversion_factor": _normalize_optional_decimal_input(
                    conversion_factor, "conversion_factor"
                ),
            }
        )
        return _to_jsonable(run_write(lambda conn: Expenses(conn).update(expense_id, payload)))

    @register_tool(
        annotations=_UPDATE,
        description="Archive an NK expense position (NK-Kostenposition). Reversible via restore_expense.",
    )
    def archive_expense(expense_id: int) -> dict[str, Any]:
        _require_positive_id(expense_id, "expense_id")
        return _to_jsonable(run_write(lambda conn: Expenses(conn).archive(expense_id)))

    @register_tool(
        annotations=_UPDATE,
        description="Restore an archived NK expense position (NK-Kostenposition).",
    )
    def restore_expense(expense_id: int) -> dict[str, Any]:
        _require_positive_id(expense_id, "expense_id")
        return _to_jsonable(run_write(lambda conn: Expenses(conn).restore(expense_id)))

    # ------------------------------------------------------------------
    # Cost Bookings & Yearly Costs (Kostenbuchungen & Jahreskosten)
    # ------------------------------------------------------------------

    @register_tool(
        annotations=_READ_ONLY,
        description="List all recorded actual cost bookings (Kostenbuchungen).",
    )
    def list_cost_bookings() -> dict[str, Any]:
        bookings = run_read(lambda conn: CostBookings(conn).list_bookings())
        return {"cost_bookings": _to_jsonable(bookings)}

    @register_tool(
        annotations=_READ_ONLY,
        description=(
            "Get annual costs (Jahreskosten) by booking year for an object and its child objects, "
            "split into recoverable costs, non-recoverable costs, depreciation (AfA), and undated invoices."
        ),
    )
    def get_yearly_costs(
        year: int,
        object_type: ObjectType,
        object_id: int,
    ) -> dict[str, Any]:
        if year < 1900 or year > 9998:
            raise ValueError("year must be between 1900 and 9998")
        _require_positive_id(object_id, "object_id")
        return _to_jsonable(
            run_read(lambda conn: CostBookings(conn).for_year(year, object_type, object_id))
        )

    @register_tool(
        annotations=_CREATE,
        description=(
            "Create a cost booking (Kostenbuchung) for an actual invoice. Set is_recoverable=true "
            "for umlagefähige Kosten or false for nicht umlagefähige Kosten; optionally link an NK expense_id."
        ),
    )
    def create_cost_booking(
        object_type: ObjectType,
        object_id: int,
        label: str,
        booking_date: str,
        amount: DecimalInput,
        is_recoverable: bool,
        expense_id: int | None = None,
    ) -> dict[str, Any]:
        _require_positive_id(object_id, "object_id")
        if expense_id is not None:
            _require_positive_id(expense_id, "expense_id")
        payload = {
            "object_type": object_type,
            "object_id": object_id,
            "label": label,
            "booking_date": Date.from_isoformat(booking_date).isoformat(),
            "amount": _normalize_decimal_input(amount, "amount"),
            "is_recoverable": is_recoverable,
            "expense_id": expense_id,
        }
        return _to_jsonable(run_write(lambda conn: CostBookings(conn).create(payload)))

    @register_tool(
        annotations=_UPDATE,
        description="Update an existing cost booking (Kostenbuchung).",
    )
    def update_cost_booking(
        booking_id: int,
        object_type: ObjectType,
        object_id: int,
        label: str,
        booking_date: str,
        amount: DecimalInput,
        is_recoverable: bool,
        expense_id: int | None = None,
    ) -> dict[str, Any]:
        _require_positive_id(booking_id, "booking_id")
        _require_positive_id(object_id, "object_id")
        if expense_id is not None:
            _require_positive_id(expense_id, "expense_id")
        payload = {
            "object_type": object_type,
            "object_id": object_id,
            "label": label,
            "booking_date": Date.from_isoformat(booking_date).isoformat(),
            "amount": _normalize_decimal_input(amount, "amount"),
            "is_recoverable": is_recoverable,
            "expense_id": expense_id,
        }
        return _to_jsonable(run_write(lambda conn: CostBookings(conn).update(booking_id, payload)))

    @register_tool(
        annotations=_UPDATE,
        description="Set the missing booking_date (YYYY-MM-DD) on an existing one-time NK invoice.",
    )
    def complete_invoice_booking_date(expense_id: int, booking_date: str) -> dict[str, Any]:
        _require_positive_id(expense_id, "expense_id")
        normalized = Date.from_isoformat(booking_date).isoformat()
        return _to_jsonable(
            run_write(lambda conn: CostBookings(conn).complete_invoice_date(expense_id, normalized))
        )

    # ------------------------------------------------------------------
    # Depreciation (Abschreibungen / AfA)
    # ------------------------------------------------------------------

    @register_tool(
        annotations=_READ_ONLY,
        description="List all linear depreciation assets (Abschreibungsobjekte).",
    )
    def list_depreciation_assets() -> dict[str, Any]:
        assets = run_read(lambda conn: Depreciation(conn).list_assets())
        return {"depreciation_assets": _to_jsonable(assets)}

    @register_tool(
        annotations=_READ_ONLY,
        description="Calculate the linear monthly-accurate depreciation (AfA) schedule for a calendar year.",
    )
    def get_depreciation_schedule(year: int) -> dict[str, Any]:
        _require_positive_id(year, "year")
        return _to_jsonable(run_read(lambda conn: Depreciation(conn).schedule_for_year(year)))

    @register_tool(
        annotations=_CREATE,
        description=(
            "Create a linear depreciation asset (Abschreibungsobjekt). Identify the target either "
            "via object_type + object_id (property/building/unit/room) or via property_id."
        ),
    )
    def create_depreciation_asset(
        asset_name: str,
        acquisition_cost: DecimalInput,
        building_share_percent: DecimalInput,
        useful_life_years: int,
        placed_in_service: str,
        object_type: ObjectType | None = None,
        object_id: int | None = None,
        property_id: int | None = None,
    ) -> dict[str, Any]:
        if property_id is not None:
            _require_positive_id(property_id, "property_id")
        if object_id is not None:
            _require_positive_id(object_id, "object_id")
        payload = _compact_payload(
            {
                "property_id": property_id,
                "object_type": object_type,
                "object_id": object_id,
                "asset_name": asset_name,
                "acquisition_cost": _normalize_decimal_input(acquisition_cost, "acquisition_cost"),
                "building_share_percent": _normalize_decimal_input(
                    building_share_percent, "building_share_percent"
                ),
                "useful_life_years": useful_life_years,
                "placed_in_service": Date.from_isoformat(placed_in_service).isoformat(),
            }
        )
        return _to_jsonable(run_write(lambda conn: Depreciation(conn).create_asset(payload)))

    # ------------------------------------------------------------------
    # Settlements (Nebenkostenabrechnung & Zahlungszuordnung)
    # ------------------------------------------------------------------

    @register_tool(
        annotations=_READ_ONLY,
        description=(
            "Calculate the utility settlement (Nebenkostenabrechnung) for period_start..period_end "
            "(YYYY-MM-DD). Provide exactly one of property_id or standalone unit_id."
        ),
    )
    def calculate_settlement(
        period_start: str,
        period_end: str,
        property_id: int | None = None,
        unit_id: int | None = None,
    ) -> dict[str, Any]:
        if (property_id is None) == (unit_id is None):
            raise ValueError("settlement requires exactly one property or standalone unit")
        if property_id is not None:
            _require_positive_id(property_id, "property_id")
        if unit_id is not None:
            _require_positive_id(unit_id, "unit_id")
        start_iso = Date.from_isoformat(period_start).isoformat()
        end_iso = Date.from_isoformat(period_end).isoformat()
        return _to_jsonable(
            run_read(lambda conn: Settlements(conn).for_period(property_id, start_iso, end_iso, unit_id))
        )

    @register_tool(
        annotations=_READ_ONLY,
        description=(
            "Find an existing settlement run ID for a calendar year and exactly one target "
            "(property_id or standalone unit_id)."
        ),
    )
    def find_settlement_run(
        year: int,
        property_id: int | None = None,
        unit_id: int | None = None,
    ) -> dict[str, Any]:
        if year < 1900 or year > 9999:
            raise ValueError("year must be between 1900 and 9999")
        if (property_id is None) == (unit_id is None):
            raise ValueError("settlement run requires exactly one property or standalone unit")
        if property_id is not None:
            _require_positive_id(property_id, "property_id")
        if unit_id is not None:
            _require_positive_id(unit_id, "unit_id")
        run_id = run_read(lambda conn: find_settlement_run_id(conn, property_id, unit_id, year))
        return {"id": run_id}

    @register_tool(
        annotations=_READ_ONLY,
        description="Get the full overview of a settlement run including lease shares and payment assignments.",
    )
    def get_settlement_run_overview(settlement_id: str) -> dict[str, Any]:
        if not settlement_id.strip():
            raise ValueError("settlement_id is required")
        return _to_jsonable(
            run_read(lambda conn: read_settlement_run_overview(conn, settlement_id))
        )

    @register_tool(
        annotations=_CREATE,
        description=(
            "Create or open a settlement run (Abrechnungslauf) for a calendar year and exactly one "
            "target (property_id or standalone unit_id)."
        ),
    )
    def create_settlement_run(
        year: int,
        property_id: int | None = None,
        unit_id: int | None = None,
    ) -> dict[str, Any]:
        if year < 1900 or year > 9999:
            raise ValueError("year must be between 1900 and 9999")
        if (property_id is None) == (unit_id is None):
            raise ValueError("settlement run requires exactly one property or standalone unit")
        if property_id is not None:
            _require_positive_id(property_id, "property_id")
        if unit_id is not None:
            _require_positive_id(unit_id, "unit_id")
        payload = {"property_id": property_id, "unit_id": unit_id, "year": year}
        run, created = run_write(lambda conn: create_or_open_settlement_run(conn, payload))
        return _to_jsonable({**run, "created": created})

    @register_tool(
        annotations=_UPDATE,
        description=(
            "Import GnuCash advance payments for period_start..period_end (YYYY-MM-DD) and recalculate "
            "the settlement. Provide exactly one of property_id or standalone unit_id."
        ),
    )
    def refresh_settlement_payments(
        period_start: str,
        period_end: str,
        property_id: int | None = None,
        unit_id: int | None = None,
    ) -> dict[str, Any]:
        if (property_id is None) == (unit_id is None):
            raise ValueError("settlement requires exactly one property or standalone unit")
        if property_id is not None:
            _require_positive_id(property_id, "property_id")
        if unit_id is not None:
            _require_positive_id(unit_id, "unit_id")
        start_iso = Date.from_isoformat(period_start).isoformat()
        end_iso = Date.from_isoformat(period_end).isoformat()

        def _refresh(conn: sqlite3.Connection) -> dict[str, Any]:
            imported = import_gnucash_payments_for_period(
                conn, property_id, start_iso, end_iso, unit_id, reader=gnucash_reader
            )
            settlement = Settlements(conn).for_period(property_id, start_iso, end_iso, unit_id)
            return {"import": imported, "settlement": settlement}

        return _to_jsonable(run_write(_refresh))

    @register_tool(
        annotations=_UPDATE,
        description="Import/refresh GnuCash advance payments for a settlement run and return its updated overview.",
    )
    def refresh_settlement_run_payments(settlement_id: str) -> dict[str, Any]:
        if not settlement_id.strip():
            raise ValueError("settlement_id is required")

        def _refresh(conn: sqlite3.Connection) -> dict[str, Any]:
            imported = run_refresh_settlement_run_payments(
                conn, settlement_id, reader=gnucash_reader
            )
            overview = read_settlement_run_overview(conn, settlement_id)
            return {"import": imported, "overview": overview}

        return _to_jsonable(run_write(_refresh))

    @register_tool(
        annotations=_UPDATE,
        description="Mark all open GnuCash advance payments in a settlement run as considered.",
    )
    def consider_all_settlement_payments(settlement_id: str) -> dict[str, Any]:
        if not settlement_id.strip():
            raise ValueError("settlement_id is required")
        return _to_jsonable(
            run_write(lambda conn: run_consider_all_settlement_payments(conn, settlement_id))
        )

    @register_tool(
        annotations=_UPDATE,
        description="Mark a single GnuCash payment (split_guid) as considered in a settlement run.",
    )
    def consider_settlement_payment(settlement_id: str, split_guid: str) -> dict[str, Any]:
        if not settlement_id.strip():
            raise ValueError("settlement_id is required")
        if not split_guid.strip():
            raise ValueError("split_guid is required")
        return _to_jsonable(
            run_write(
                lambda conn: set_settlement_payment_considered(conn, settlement_id, split_guid, True)
            )
        )

    @register_tool(
        annotations=_UPDATE,
        description="Unassign a GnuCash payment (split_guid) from a settlement run (reversible).",
    )
    def unassign_settlement_payment(settlement_id: str, split_guid: str) -> dict[str, Any]:
        if not settlement_id.strip():
            raise ValueError("settlement_id is required")
        if not split_guid.strip():
            raise ValueError("split_guid is required")
        return _to_jsonable(
            run_write(
                lambda conn: set_settlement_payment_considered(conn, settlement_id, split_guid, False)
            )
        )

    # ------------------------------------------------------------------
    # Linked Documents (Verknüpfte Dokumente)
    # ------------------------------------------------------------------

    @register_tool(
        annotations=_READ_ONLY,
        description="List metadata of documents linked to an expense, tenant, or lease.",
    )
    def list_linked_documents(owner_type: DocumentOwner, owner_id: int) -> dict[str, Any]:
        _require_positive_id(owner_id, "owner_id")
        return _to_jsonable(
            run_read(
                lambda conn: LinkedDocuments(conn, paperless_adapter).list(
                    owner_type, owner_id, refresh_queued_tasks=False
                )
            )
        )

    @register_tool(
        annotations=_CREATE,
        description=(
            "Attach one or more documents to an expense, tenant, or lease. Each item in documents "
            "must supply either paperless_document_id or filename + content_type + content_base64."
        ),
    )
    def add_linked_documents(
        owner_type: DocumentOwner,
        owner_id: int,
        documents: list[dict[str, Any]],
    ) -> dict[str, Any]:
        _require_positive_id(owner_id, "owner_id")
        if not documents:
            raise ValueError("documents must contain at least one entry")
        payload = {"documents": [_compact_payload(item) for item in documents]}
        prepared = run_read(
            lambda conn: LinkedDocuments(conn, paperless_adapter).prepare_add(
                owner_type, owner_id, payload
            )
        )
        return _to_jsonable(
            run_write(
                lambda conn: LinkedDocuments(conn, paperless_adapter).persist_add(
                    owner_type, owner_id, prepared
                )
            )
        )

    # ------------------------------------------------------------------
    # MCP Resources (Read-only JSON snapshots)
    # ------------------------------------------------------------------

    if not include_resources:
        return

    @mcp.resource(
        "easyprent://dashboard/summary",
        name="dashboard_summary",
        title="EasyPrent Dashboard Summary",
        description="Aggregate entity counts and user roles.",
        mime_type="application/json",
    )
    def dashboard_summary_resource() -> str:
        return json.dumps(
            _to_jsonable(run_read(lambda conn: Dashboard(conn).summary())),
            ensure_ascii=False,
            indent=2,
        )

    @mcp.resource(
        "easyprent://assets",
        name="assets",
        title="EasyPrent Asset Registry",
        description="Organizations, properties, buildings, units, and rooms.",
        mime_type="application/json",
    )
    def assets_resource() -> str:
        return json.dumps(
            _to_jsonable(run_read(lambda conn: AssetRegistry(conn).list_assets())),
            ensure_ascii=False,
            indent=2,
        )

    @mcp.resource(
        "easyprent://tenancy",
        name="tenancy",
        title="EasyPrent Tenants and Leases",
        description="All tenants and rental contracts.",
        mime_type="application/json",
    )
    def tenancy_resource() -> str:
        return json.dumps(
            _to_jsonable(run_read(lambda conn: Tenancy(conn).list_tenancy())),
            ensure_ascii=False,
            indent=2,
        )

    @mcp.resource(
        "easyprent://expenses",
        name="expenses",
        title="EasyPrent NK Expense Positions",
        description="All NK expense positions and expense categories.",
        mime_type="application/json",
    )
    def expenses_resource() -> str:
        return json.dumps(
            _to_jsonable(run_read(lambda conn: Expenses(conn).list_expenses())),
            ensure_ascii=False,
            indent=2,
        )

    @mcp.resource(
        "easyprent://depreciation/assets",
        name="depreciation_assets",
        title="EasyPrent Depreciation Assets",
        description="All linear depreciation assets (AfA).",
        mime_type="application/json",
    )
    def depreciation_assets_resource() -> str:
        return json.dumps(
            {"depreciation_assets": _to_jsonable(run_read(lambda conn: Depreciation(conn).list_assets()))},
            ensure_ascii=False,
            indent=2,
        )

    @mcp.resource(
        "easyprent://activity-log",
        name="activity_log",
        title="EasyPrent Database Activity Log",
        description="Timestamped history of all database write actions.",
        mime_type="application/json",
    )
    def activity_log_resource() -> str:
        return json.dumps(
            _to_jsonable(run_read(lambda conn: ActivityLog(conn).list_entries())),
            ensure_ascii=False,
            indent=2,
        )


def create_mcp_server(
    config: AppConfig,
    *,
    gnucash_reader: GnuCashReader | None = None,
    paperless: PaperlessAdapter | None = None,
) -> MCPServer:
    """Create a configured MCPServer bound to a specific AppConfig."""
    mcp = MCPServer(
        name="easyprent-accounting",
        instructions=SERVER_INSTRUCTIONS,
    )
    register_mcp_tools(
        mcp,
        config,
        gnucash_reader=gnucash_reader,
        paperless=paperless,
        include_resources=True,
    )
    return mcp


class _McpHttpGuardASGIApp:
    """Enforce JSON-only MCP HTTP (no SSE) and the configured MCP API key."""

    def __init__(self, app: ASGIApp, db_path: Path) -> None:
        self._app = app
        self._db_path = db_path

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            candidate = _extract_api_key(Headers(scope=scope))
            connection = get_connection(self._db_path, check_same_thread=False)
            try:
                authorized = verify_mcp_api_key(connection, candidate)
            finally:
                connection.close()
            if not authorized:
                response = JSONResponse(
                    status_code=401,
                    content={
                        "error": {
                            "code": "unauthorized",
                            "reason": "Valid MCP API key required",
                        }
                    },
                    headers={"WWW-Authenticate": "Bearer"},
                )
                await response(scope, receive, send)
                return
            if scope.get("method") == "GET":
                response = JSONResponse(
                    status_code=405,
                    content={
                        "error": {
                            "code": "method_not_allowed",
                            "reason": "SSE streams are disabled; use HTTP POST with application/json",
                        }
                    },
                    headers={"Allow": "POST, DELETE"},
                )
                await response(scope, receive, send)
                return

            response_chunks: list[bytes] = []
            response_status = 200

            async def logging_send(message: Any) -> None:
                nonlocal response_status
                if message.get("type") == "http.response.start":
                    response_status = int(message.get("status", 200))
                elif message.get("type") == "http.response.body":
                    body = message.get("body", b"")
                    if body:
                        response_chunks.append(body)
                    if not message.get("more_body", False) and response_chunks:
                        _log_mcp_http_error(response_status, b"".join(response_chunks))
                await send(message)

            await self._app(scope, receive, logging_send)
            return
        await self._app(scope, receive, send)


def _log_mcp_http_error(status: int, raw_body: bytes) -> None:
    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        if status >= 400:
            logger.warning("MCP HTTP error %s: %s", status, raw_body[:300])
        return
    if not isinstance(payload, dict):
        return
    if "error" in payload:
        logger.warning("MCP JSON-RPC error (HTTP %s): %s", status, payload["error"])
        return
    result = payload.get("result")
    if isinstance(result, dict) and result.get("isError"):
        content = result.get("content") or []
        message = content[0].get("text") if content and isinstance(content[0], dict) else result
        logger.warning("MCP tool error (HTTP %s): %s", status, message)


def _extract_api_key(headers: Headers) -> str | None:
    authorization = headers.get("authorization", "").strip()
    if authorization:
        scheme, _, token = authorization.partition(" ")
        if scheme.lower() == "bearer" and token.strip():
            return token.strip()
    api_key = headers.get("x-api-key", "").strip()
    return api_key or None


def create_mcp_http_routes(
    mcp: MCPServer,
    config: AppConfig,
    *,
    host: str = "0.0.0.0",
    streamable_http_path: str = DEFAULT_STREAMABLE_HTTP_PATH,
) -> list[BaseRoute]:
    """Build JSON-only Streamable HTTP routes with live database-backed API key enforcement."""
    mcp_http_app = mcp.streamable_http_app(
        streamable_http_path=streamable_http_path,
        json_response=True,
        host=host,
    )
    wrapped: list[BaseRoute] = []
    for route in mcp_http_app.routes:
        if isinstance(route, Route):
            wrapped.append(
                Route(
                    route.path,
                    endpoint=_McpHttpGuardASGIApp(route.app, config.db_path),
                    name=route.name,
                    include_in_schema=False,
                )
            )
        else:
            wrapped.append(route)
    return wrapped


def run_mcp_server(
    config: AppConfig,
    *,
    transport: Literal["stdio", "streamable-http"] = "stdio",
    host: str = DEFAULT_MCP_HOST,
    port: int = DEFAULT_MCP_PORT,
) -> int:
    """Validate the database schema and run the MCP server on the requested transport."""
    try:
        prepare_database(config.db_path)
    except (OSError, RuntimeError) as error:
        print(f"MCP-Serverstart fehlgeschlagen: {error}", file=sys.stderr)
        return 1

    mcp = create_mcp_server(config)
    if transport == "streamable-http":
        http_app = Starlette(
            routes=create_mcp_http_routes(mcp, config, host=host),
            lifespan=lambda _: mcp.session_manager.run(),
        )
        uvicorn.run(http_app, host=host, port=port)
        return 0
    mcp.run(transport=transport)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="EasyPrent Accounting MCP server")
    parser.add_argument(
        "--transport",
        choices=("stdio", "streamable-http"),
        default="stdio",
        help="MCP transport mode (default: stdio)",
    )
    parser.add_argument(
        "--database",
        type=Path,
        help="Override SQLite database path (defaults to EASYPRENT_DB_PATH or project database)",
    )
    parser.add_argument(
        "--host",
        default=DEFAULT_MCP_HOST,
        help="Host for standalone streamable-http transport (default: 127.0.0.1)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=DEFAULT_MCP_PORT,
        help="Port for standalone streamable-http transport (default: 8021)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    env = dict(os.environ)
    if args.database is not None:
        env["EASYPRENT_DB_PATH"] = str(args.database)
    config = load_config(env)
    return run_mcp_server(
        config,
        transport=args.transport,
        host=args.host,
        port=args.port,
    )


if __name__ == "__main__":
    raise SystemExit(main())
