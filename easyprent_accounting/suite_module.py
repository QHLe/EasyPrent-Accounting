"""Management Suite plugin adapter for `EasyPrent-Accounting` (`realestate` Module)."""

from __future__ import annotations

from collections.abc import AsyncGenerator, Callable, Coroutine
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import date
from typing import TYPE_CHECKING, Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field

from easyprent_accounting.asset_registry import AssetRegistry
from easyprent_accounting.config import AppConfig, load_config
from easyprent_accounting.cost_bookings import CostBookings
from easyprent_accounting.db import get_connection
from easyprent_accounting.domain import DomainError
from easyprent_accounting.http_activity_log import router as activity_log_router
from easyprent_accounting.http_asset_registry import router as asset_router
from easyprent_accounting.http_cost_bookings import router as cost_bookings_router
from easyprent_accounting.http_dashboard import router as dashboard_router
from easyprent_accounting.http_depreciation import router as depreciation_router
from easyprent_accounting.http_expenses import router as expenses_router
from easyprent_accounting.http_linked_documents import router as linked_documents_router
from easyprent_accounting.http_metering import router as metering_router
from easyprent_accounting.http_models import ErrorDetail, ErrorResponse
from easyprent_accounting.http_settings import router as settings_router
from easyprent_accounting.http_settlement_documents import router as settlement_documents_router
from easyprent_accounting.http_settlements import router as settlements_router
from easyprent_accounting.http_tenancy import router as tenancy_router
from easyprent_accounting.integrations.gnucash import (
    GnuCashAccount,
    GnuCashIntegrationError,
    GnuCashPayment,
)
from easyprent_accounting.integrations.paperless import paperless_document_url
from easyprent_accounting.mcp_server import register_mcp_tools
from easyprent_accounting.runtime_schema import prepare_database
from easyprent_accounting.tenancy import Tenancy

if TYPE_CHECKING:
    from mcp.server.mcpserver import MCPServer
    from suite_core import ArchivePort, LedgerPort, ModuleManifest, SuiteContext


class SuiteLedgerReader:
    """Adapts `suite_core.LedgerPort` (Beancount & piecash) to EasyPrent's `GnuCashReader`."""

    provides_connection = True

    def __init__(self, ledger: LedgerPort | None, *, default_ledger_id: str = "main") -> None:
        self._ledger = ledger
        self._default_ledger_id = default_ledger_id

    def _resolve_ledger_id(self, settings: dict[str, Any]) -> tuple[LedgerPort, str]:
        if self._ledger is None:
            raise GnuCashIntegrationError("Suite LedgerPort is not configured")
        ledger_id = str(settings.get("ledger_id") or self._default_ledger_id).strip()
        if not ledger_id:
            raise GnuCashIntegrationError("ledger_id is required")
        return self._ledger, ledger_id

    def list_accounts(self, settings: dict[str, Any]) -> list[GnuCashAccount]:
        from suite_core import LedgerError

        ledger, ledger_id = self._resolve_ledger_id(settings)
        try:
            accounts = ledger.list_accounts(ledger_id)
        except LedgerError as exc:
            raise GnuCashIntegrationError(str(exc)) from exc
        return [
            GnuCashAccount(
                guid=a.account_id,
                name=a.full_name.rsplit(":", 1)[-1],
                full_name=a.full_name,
                parent_guid=a.parent_id,
            )
            for a in accounts
        ]

    def list_payments(
        self,
        settings: dict[str, Any],
        account_guids: set[str],
        period_start: date,
        period_end: date,
    ) -> list[GnuCashPayment]:
        from suite_core import LedgerError

        ledger, ledger_id = self._resolve_ledger_id(settings)
        payments: list[GnuCashPayment] = []
        try:
            for account_id in sorted(account_guids):
                entries = ledger.search_entries(
                    ledger_id,
                    account_id=account_id,
                    start_date=period_start,
                    end_date=period_end,
                )
                for entry in entries:
                    tx_id = entry.entry_id or ""
                    for idx, posting in enumerate(entry.postings):
                        if posting.account_id == account_id:
                            payments.append(
                                GnuCashPayment(
                                    split_guid=f"{tx_id}:{idx}",
                                    transaction_guid=tx_id,
                                    account_guid=account_id,
                                    booking_date=entry.entry_date,
                                    amount=posting.amount,
                                    description=entry.description,
                                )
                            )
        except LedgerError as exc:
            raise GnuCashIntegrationError(str(exc)) from exc
        payments.sort(key=lambda p: (p.booking_date, p.transaction_guid, p.split_guid))
        return payments


class SuiteArchiveAdapter:
    """Adapts `suite_core.ArchivePort` to EasyPrent's `PaperlessAdapter`."""

    provides_credentials = True

    def __init__(self, archive: ArchivePort | None, *, base_url: str = "") -> None:
        self._archive = archive
        self.base_url = base_url if (archive is not None and archive.is_enabled()) else ""

    def check_reachability(self, base_url: str, token: str) -> tuple[bool, str]:
        del base_url, token
        if self._archive is None or not self._archive.is_enabled():
            return False, "Suite ArchivePort is disabled."
        return True, "Suite ArchivePort active."

    def upload_document(
        self,
        base_url: str,
        token: str,
        filename: str,
        content_type: str,
        content_blob: bytes,
    ) -> dict[str, Any]:
        from suite_core import ArchiveIntegrationError

        del token
        if self._archive is None or not self._archive.is_enabled():
            raise ArchiveIntegrationError("Suite ArchivePort is disabled.")
        result = self._archive.upload_document(
            filename=filename,
            content=content_blob,
            content_type=content_type,
        )
        effective_base = self.base_url or base_url
        return {
            "paperless_document_id": result.document_id,
            "paperless_task_id": result.task_id,
            "paperless_reference_url": (
                paperless_document_url(effective_base, result.document_id)
                if result.document_id and effective_base
                else None
            ),
            "upload_status": "paperless_uploaded" if result.document_id else "paperless_queued",
            "upload_error": None,
        }

    def resolve_task(self, base_url: str, token: str, task_id: str) -> dict[str, Any]:
        from suite_core import ArchiveIntegrationError

        del base_url, token
        if self._archive is None or not self._archive.is_enabled():
            raise ArchiveIntegrationError("Suite ArchivePort is disabled.")
        result = self._archive.resolve_upload_task(task_id)
        return {
            "upload_status": "paperless_uploaded" if result.document_id else "paperless_queued",
            "paperless_document_id": result.document_id,
            "upload_error": None,
        }

    def download_document(
        self,
        base_url: str,
        token: str,
        paperless_document_id: str,
        fallback_filename: str,
        fallback_content_type: str = "application/octet-stream",
    ) -> dict[str, Any]:
        del base_url, token, paperless_document_id, fallback_filename, fallback_content_type
        raise ValueError("Direct Paperless binary download is managed via Paperless web view.")


class _SuiteEasyPrentRoute(APIRoute):
    """Maps EasyPrent `DomainError` and `ValueError` to `422` without mutating host handlers."""

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        original_handler = super().get_route_handler()

        async def wrapped_handler(request: Request) -> Response:
            try:
                return await original_handler(request)
            except DomainError as exc:
                return JSONResponse(
                    status_code=422,
                    content=ErrorResponse(
                        error=ErrorDetail(code=exc.code, reason=exc.reason)
                    ).model_dump(mode="json"),
                )
            except ValueError as exc:
                return JSONResponse(
                    status_code=422,
                    content=ErrorResponse(
                        error=ErrorDetail(
                            code="invalid_value", reason=str(exc) or "Invalid value"
                        )
                    ).model_dump(mode="json"),
                )

        return wrapped_handler


def _strip_api_prefix(source_router: APIRouter, target_router: APIRouter) -> None:
    for route in source_router.routes:
        if isinstance(route, APIRoute):
            stripped_path = route.path.removeprefix("/api") or "/"
            target_router.add_api_route(
                stripped_path,
                route.endpoint,
                methods=list(route.methods or ()),
                status_code=route.status_code,
                response_model=route.response_model,
                response_class=route.response_class,
                responses=route.responses,
                name=route.name,
            )


class PropertyCreateInput(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    organization_name: str = "Default Organization"
    name: str = Field(min_length=1)
    street: str = Field(min_length=1)
    city: str = Field(min_length=1)
    postal_code: str = Field(min_length=1)


class CostBookingInput(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    object_type: str = "property"
    object_id: int = Field(gt=0)
    label: str = Field(min_length=1)
    booking_date: date
    amount: str
    currency: str = "EUR"
    is_recoverable: bool = True


class LinkArchiveInput(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    document_id: str = Field(min_length=1)
    label: str = "property_document"


class RealEstateSuiteModule:
    """`SuiteModule` exposing `EasyPrent-Accounting` under `/api/modules/realestate`."""

    def __init__(self) -> None:
        from suite_core import ModuleManifest

        self._manifest = ModuleManifest(
            module_id="realestate",
            title="Real Estate",
            version="0.1.0",
            capabilities=("realestate", "tenancy", "utility_settlements"),
        )

    @property
    def manifest(self) -> ModuleManifest:
        return self._manifest

    @asynccontextmanager
    async def lifespan(self, ctx: SuiteContext) -> AsyncGenerator[None]:
        db_path = ctx.module_db_path("realestate")
        db_path.parent.mkdir(parents=True, exist_ok=True)
        prepare_database(db_path)
        yield

    def _build_runtime_bindings(
        self, ctx: SuiteContext
    ) -> tuple[AppConfig, SuiteLedgerReader, SuiteArchiveAdapter]:
        db_path = ctx.module_db_path("realestate")
        db_path.parent.mkdir(parents=True, exist_ok=True)
        prepare_database(db_path)

        default_ledger = (
            next(iter(ctx.config.ledgers), "main")
            if ctx.config and ctx.config.ledgers
            else "main"
        )
        ledger_reader = SuiteLedgerReader(ctx.ledger, default_ledger_id=default_ledger)
        archive_base_url = (
            str(ctx.config.archive.base_url or "")
            if ctx.config is not None and ctx.config.archive is not None
            else ""
        )
        paperless_adapter = SuiteArchiveAdapter(ctx.archive, base_url=archive_base_url)
        ep_config = replace(load_config({}), db_path=db_path)
        return ep_config, ledger_reader, paperless_adapter

    def register_mcp_tools(
        self,
        mcp: MCPServer,
        ctx: SuiteContext,
        *,
        include_resources: bool = True,
        tool_name_prefix: str = "",
    ) -> None:
        """Register EasyPrent domain MCP tools on a shared Suite Host ``MCPServer``.

        Resolves the isolated ``realestate`` SQLite database from ``ctx`` and injects
        ``SuiteLedgerReader`` (``LedgerPort``) and ``SuiteArchiveAdapter``
        (``ArchivePort``) into ``easyprent_accounting.mcp_server.register_mcp_tools``.
        """
        ep_config, ledger_reader, paperless_adapter = self._build_runtime_bindings(ctx)
        register_mcp_tools(
            mcp,
            ep_config,
            gnucash_reader=ledger_reader,
            paperless=paperless_adapter,
            include_resources=include_resources,
            tool_name_prefix=tool_name_prefix,
        )

    def create_router(self, ctx: SuiteContext) -> APIRouter:
        ep_config, ledger_reader, paperless_adapter = self._build_runtime_bindings(ctx)
        db_path = ep_config.db_path

        async def _bind_request_state(request: Request) -> None:
            request.state.easyprent_config = ep_config
            request.state.easyprent_gnucash_reader = ledger_reader
            request.state.easyprent_paperless = paperless_adapter

        router = APIRouter(
            route_class=_SuiteEasyPrentRoute,
            dependencies=[Depends(_bind_request_state)],
        )

        for domain_router in (
            expenses_router,
            cost_bookings_router,
            asset_router,
            metering_router,
            tenancy_router,
            settings_router,
            linked_documents_router,
            settlements_router,
            settlement_documents_router,
            depreciation_router,
            dashboard_router,
            activity_log_router,
        ):
            _strip_api_prefix(domain_router, router)

        @router.get("/assets")
        def list_assets() -> dict[str, Any]:
            conn = get_connection(db_path, check_same_thread=False)
            try:
                return AssetRegistry(conn).list_assets()
            finally:
                conn.close()

        @router.post("/properties", status_code=201)
        def create_property(body: PropertyCreateInput) -> dict[str, Any]:
            conn = get_connection(db_path, check_same_thread=False)
            try:
                conn.execute("BEGIN")
                registry = AssetRegistry(conn)
                assets = registry.list_assets()
                orgs = assets.get("organizations", [])
                org = next((o for o in orgs if o.get("name") == body.organization_name), None)
                if org is None:
                    org = registry.create_organization(
                        {"name": body.organization_name, "organization_type": "private"}
                    )
                created = registry.create_property(
                    {
                        "organization_id": org["id"],
                        "name": body.name,
                        "street": body.street,
                        "city": body.city,
                        "postal_code": body.postal_code,
                    }
                )
                conn.commit()
                return created
            except (DomainError, ValueError) as exc:
                conn.rollback()
                raise HTTPException(status_code=422, detail=str(exc)) from exc
            finally:
                conn.close()

        @router.get("/tenancy")
        def list_tenancy() -> dict[str, Any]:
            conn = get_connection(db_path, check_same_thread=False)
            try:
                return Tenancy(conn).list_tenancy()
            finally:
                conn.close()

        @router.get("/cost-bookings")
        def list_cost_bookings() -> list[dict[str, Any]]:
            conn = get_connection(db_path, check_same_thread=False)
            try:
                return CostBookings(conn).list_bookings()
            finally:
                conn.close()

        @router.post("/cost-bookings", status_code=201)
        def create_cost_booking(body: CostBookingInput) -> dict[str, Any]:
            conn = get_connection(db_path, check_same_thread=False)
            try:
                conn.execute("BEGIN")
                created = CostBookings(conn).create(
                    {
                        "object_type": body.object_type,
                        "object_id": body.object_id,
                        "label": body.label,
                        "booking_date": body.booking_date.isoformat(),
                        "amount": body.amount,
                        "currency": body.currency,
                        "is_recoverable": body.is_recoverable,
                    }
                )
                conn.commit()
                return created
            except (DomainError, ValueError) as exc:
                conn.rollback()
                raise HTTPException(status_code=422, detail=str(exc)) from exc
            finally:
                conn.close()

        @router.get("/ledger-payments")
        def preview_ledger_prepayments(
            ledger_id: Annotated[str, Query(min_length=1)],
            account_id: Annotated[str, Query(min_length=1)],
            period_start: Annotated[date, Query()],
            period_end: Annotated[date, Query()],
        ) -> list[dict[str, Any]]:
            try:
                payments = ledger_reader.list_payments(
                    {"ledger_id": ledger_id},
                    {account_id},
                    period_start,
                    period_end,
                )
            except GnuCashIntegrationError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            return [
                {
                    "split_guid": p.split_guid,
                    "transaction_guid": p.transaction_guid,
                    "account_guid": p.account_guid,
                    "booking_date": p.booking_date.isoformat(),
                    "amount": str(p.amount),
                    "description": p.description,
                }
                for p in payments
            ]

        @router.post("/properties/{property_id}/archive-links", status_code=201)
        def link_property_document(property_id: int, body: LinkArchiveInput) -> dict[str, Any]:
            from suite_core import (
                ArchiveDocumentNotFoundError,
                ArchiveIntegrationError,
                EntityReference,
            )

            conn = get_connection(db_path, check_same_thread=False)
            try:
                target = AssetRegistry(conn).resolve_target("property", property_id)
            finally:
                conn.close()
            if target is None:
                raise HTTPException(status_code=404, detail="Property not found")
            if ctx.core_store is None:
                raise HTTPException(status_code=503, detail="Suite CoreStore unavailable")

            doc_title: str | None = None
            if ctx.archive is not None and ctx.archive.is_enabled():
                try:
                    doc_title = ctx.archive.get_document(body.document_id).title
                except ArchiveDocumentNotFoundError as exc:
                    raise HTTPException(status_code=404, detail=str(exc)) from exc
                except ArchiveIntegrationError as exc:
                    raise HTTPException(status_code=502, detail=str(exc)) from exc

            prop_ref = EntityReference("realestate", "property", str(property_id))
            doc_ref = EntityReference("paperless", "doc", body.document_id.strip())
            link = ctx.core_store.link_entities(prop_ref, doc_ref, label=body.label)
            return {
                "left": str(link.left),
                "right": str(link.right),
                "label": link.label,
                "document_title": doc_title,
            }

        return router


def create_module() -> RealEstateSuiteModule:
    """Entry-point factory registered under `management_suite.modules`."""
    return RealEstateSuiteModule()
