"""HTTP contracts for actual invoice bookings and booking-year costs."""

from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Path, Query
from pydantic import Field, StrictBool

from .cost_bookings import CostBookings
from .http_db import ReadConnection, WriteConnection
from .http_models import HttpModel, MoneyModel
from .http_depreciation import ScheduleRow
from .asset_registry import ObjectType


class CostBookingWrite(MoneyModel):
    object_type: ObjectType
    object_id: Annotated[int, Field(strict=True, gt=0)]
    label: Annotated[str, Field(min_length=1)]
    booking_date: date
    is_recoverable: StrictBool
    expense_id: Annotated[int, Field(strict=True, gt=0)] | None = None


class CostBookingResponse(CostBookingWrite):
    id: int


class AnnualCostPosition(CostBookingWrite):
    source: Literal["booking", "expense"]
    source_id: int


class UndatedCostPosition(MoneyModel):
    expense_id: int
    object_type: ObjectType
    object_id: int
    label: str
    period_start: date
    period_end: date | None


class InvoiceBookingDateWrite(HttpModel):
    booking_date: date


class InvoiceBookingDateResponse(InvoiceBookingDateWrite):
    expense_id: int


class YearlyCostsResponse(HttpModel):
    year: int
    object_type: ObjectType
    object_id: int
    recoverable_total: str
    non_recoverable_total: str
    positions: list[AnnualCostPosition]
    missing_booking_dates: list[UndatedCostPosition]
    depreciation_total: str
    depreciation_positions: list[ScheduleRow]


router = APIRouter(tags=["Cost bookings"])


@router.post("/api/v1/cost-bookings", response_model=CostBookingResponse, status_code=201)
def create_cost_booking(payload: CostBookingWrite, connection: WriteConnection) -> dict:
    return CostBookings(connection).create(payload.model_dump(mode="json"))


@router.get("/api/v1/cost-bookings", response_model=list[CostBookingResponse])
def list_cost_bookings(connection: ReadConnection) -> list[dict]:
    return CostBookings(connection).list_bookings()


@router.put("/api/v1/cost-bookings/{booking_id}", response_model=CostBookingResponse)
def update_cost_booking(
    booking_id: Annotated[int, Path(gt=0)], payload: CostBookingWrite, connection: WriteConnection,
) -> dict:
    return CostBookings(connection).update(booking_id, payload.model_dump(mode="json"))


@router.patch("/api/v1/expenses/{expense_id}/booking-date", response_model=InvoiceBookingDateResponse)
def complete_invoice_booking_date(
    expense_id: Annotated[int, Path(gt=0)], payload: InvoiceBookingDateWrite, connection: WriteConnection,
) -> dict:
    return CostBookings(connection).complete_invoice_date(expense_id, payload.booking_date.isoformat())


@router.get("/api/v1/yearly-costs", response_model=YearlyCostsResponse)
def yearly_costs(
    year: Annotated[int, Query(ge=1900, le=9998)],
    object_type: ObjectType,
    object_id: Annotated[int, Query(gt=0)],
    connection: ReadConnection,
) -> dict:
    return CostBookings(connection).for_year(year, object_type, object_id)
