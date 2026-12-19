"""HTTP contract for database activity log / action history."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query

from .activity_log import ActivityLog
from .http_db import ReadConnection
from .http_models import HttpModel


class ActivityLogEntryResponse(HttpModel):
    id: int
    occurred_at: str
    source: str
    action: str
    entity_type: str
    entity_id: str | None = None
    summary: str
    details: dict[str, Any] | None = None


class ActivityLogResponse(HttpModel):
    entries: list[ActivityLogEntryResponse]
    total_count: int
    returned_count: int
    limit: int | None = None


router = APIRouter(prefix="/api/v1/activity-log", tags=["Activity Log"])


@router.get("", response_model=ActivityLogResponse)
def list_activity_log(
    connection: ReadConnection,
    limit: str | None = Query(
        default=None,
        description="Optional count such as -5 for the last 5 entries; omit for all entries.",
    ),
) -> ActivityLogResponse:
    return ActivityLogResponse.model_validate(ActivityLog(connection).list_entries(limit))
