"""Management Suite plugin adapter for `EasyPrent-Accounting` (`realestate` Module)."""

from __future__ import annotations

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import date
from typing import TYPE_CHECKING, Annotated, Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from easyprent_accounting.asset_registry import AssetRegistry
from easyprent_accounting.cost_bookings import CostBookings
from easyprent_accounting.db import get_connection
from easyprent_accounting.domain import DomainError
from easyprent_accounting.integrations.gnucash import (
    GnuCashAccount,
    GnuCashIntegrationError,
    GnuCashPayment,
)
from easyprent_accounting.runtime_schema import prepare_database
from easyprent_accounting.tenancy import Tenancy

if TYPE_CHECKING:
    from suite_core import ArchivePort, LedgerPort, ModuleManifest, SuiteContext


class SuiteLedgerReader:
    """Adapts `suite_core.LedgerPort` (Beancount & piecash) to EasyPrent's `GnuCashReader`."""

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

    def __init__(self, archive: ArchivePort | None) -> None:
        self._archive = archive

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

        del base_url, token
        if self._archive is None or not self._archive.is_enabled():
            raise ArchiveIntegrationError("Suite ArchivePort is disabled.")
        result = self._archive.upload_document(
            filename=filename,
            content=content_blob,
            content_type=content_type,
        )
        return {"document_id": result.document_id, "task_id": result.task_id}

    def resolve_task(self, base_url: str, token: str, task_id: str) -> dict[str, Any]:
        from suite_core import ArchiveIntegrationError

        del base_url, token
        if self._archive is None or not self._archive.is_enabled():
            raise ArchiveIntegrationError("Suite ArchivePort is disabled.")
        result = self._archive.resolve_upload_task(task_id)
        return {"document_id": result.document_id, "task_id": result.task_id}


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

    def create_router(self, ctx: SuiteContext) -> APIRouter:
        db_path = ctx.module_db_path("realestate")
        db_path.parent.mkdir(parents=True, exist_ok=True)
        prepare_database(db_path)

        default_ledger = next(iter(ctx.config.ledgers), "main") if ctx.config and ctx.config.ledgers else "main"
        ledger_reader = SuiteLedgerReader(ctx.ledger, default_ledger_id=default_ledger)

        router = APIRouter()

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
