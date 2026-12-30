"""Linked document metadata and download HTTP contracts."""

from __future__ import annotations

from typing import Annotated, Literal
from urllib.parse import quote

from fastapi import APIRouter, Path, Request, Response
from pydantic import Field

from .activity_log import ActivityLog, describe_action
from .http_db import (
    ReadConnection,
    WriteConnection,
    resolve_app_config,
    resolve_paperless_adapter,
    run_short_write_transaction,
)
from .http_models import HttpModel
from .linked_documents import DocumentOwner, LinkedDocuments, get_paperless_status


OwnerPlural = Literal["expenses", "tenants", "leases"]
PositiveId = Annotated[int, Path(gt=0)]
OWNER_NAMES: dict[OwnerPlural, DocumentOwner] = {
    "expenses": "expense", "tenants": "tenant", "leases": "lease",
}
INLINE_CONTENT_TYPES = frozenset({
    "application/pdf", "image/png", "image/jpeg", "image/gif", "image/webp",
    "text/plain", "text/csv",
})


class DocumentWrite(HttpModel):
    filename: str | None = None
    content_type: str | None = None
    content_base64: str | None = None
    paperless_document_id: str | None = None


class DocumentBatchWrite(HttpModel):
    documents: Annotated[list[DocumentWrite], Field(min_length=1)]


class DocumentResponse(HttpModel):
    id: int
    filename: str
    content_type: str
    content_size: int
    paperless_document_id: str | None
    paperless_task_id: str | None
    paperless_reference_url: str | None
    upload_status: str
    upload_error: str | None
    created_at: str
    expense_id: int | None = None
    resource_type: DocumentOwner | None = None
    resource_id: int | None = None


class DocumentListResponse(HttpModel):
    documents: list[DocumentResponse]
    expense_id: int | None = None
    resource_type: DocumentOwner | None = None
    resource_id: int | None = None


class DocumentDeleteResponse(HttpModel):
    document_id: int
    deleted: bool
    expense_id: int | None = None
    resource_type: DocumentOwner | None = None
    resource_id: int | None = None


class PaperlessStatusResponse(HttpModel):
    configured: bool
    reachable: bool
    message: str
    checked_at: str


router = APIRouter(tags=["Linked Documents"])


def _refresh_pending_documents(
    resource_type: DocumentOwner, resource_id: int, request: Request,
    connection: ReadConnection, document_id: int | None = None,
) -> None:
    paperless = resolve_paperless_adapter(request)
    resolutions = LinkedDocuments(connection, paperless).resolve_queued_tasks(
        resource_type, resource_id, document_id
    )
    if resolutions:
        run_short_write_transaction(
            resolve_app_config(request).db_path,
            lambda writer: LinkedDocuments(writer, paperless).apply_task_resolutions(
                resource_type, resource_id, resolutions
            ),
        )


@router.get("/api/v1/paperless/status", response_model=PaperlessStatusResponse)
def paperless_status(request: Request, connection: ReadConnection) -> dict:
    return get_paperless_status(connection, resolve_paperless_adapter(request))


@router.get("/api/v1/{owner_type}/{owner_id}/documents", response_model=DocumentListResponse)
def list_documents(owner_type: OwnerPlural, owner_id: PositiveId, request: Request, connection: ReadConnection) -> dict:
    resource_type = OWNER_NAMES[owner_type]
    _refresh_pending_documents(resource_type, owner_id, request, connection)
    return LinkedDocuments(connection, resolve_paperless_adapter(request)).list(
        resource_type, owner_id, refresh_queued_tasks=False
    )


@router.post("/api/v1/{owner_type}/{owner_id}/documents", status_code=201, response_model=DocumentListResponse)
def add_documents(
    owner_type: OwnerPlural, owner_id: PositiveId, payload: DocumentBatchWrite,
    request: Request, connection: ReadConnection,
) -> dict:
    resource_type = OWNER_NAMES[owner_type]
    paperless = resolve_paperless_adapter(request)
    prepared = LinkedDocuments(connection, paperless).prepare_add(
        resource_type, owner_id, payload.model_dump(exclude_none=True)
    )
    def _persist_and_log(writer):
        result = LinkedDocuments(writer, paperless).persist_add(
            resource_type, owner_id, prepared
        )
        entity_type, summary = describe_action("add_documents")
        ActivityLog(writer).record(
            source="http",
            action="add_documents",
            entity_type=entity_type,
            entity_id=f"{resource_type}:{owner_id}",
            summary=summary,
            details={
                "method": request.method,
                "path": request.url.path,
                "count": len(result.get("documents", [])),
            },
        )
        return result

    return run_short_write_transaction(
        resolve_app_config(request).db_path,
        _persist_and_log,
    )


@router.delete("/api/v1/{owner_type}/{owner_id}/documents/{document_id}", response_model=DocumentDeleteResponse)
def delete_document(
    owner_type: OwnerPlural, owner_id: PositiveId, document_id: PositiveId,
    request: Request, connection: WriteConnection,
) -> dict:
    return LinkedDocuments(connection, resolve_paperless_adapter(request)).delete(
        OWNER_NAMES[owner_type], owner_id, document_id
    )


@router.get(
    "/api/v1/{owner_type}/{owner_id}/documents/{document_id}/download",
    response_class=Response,
)
def download_document(
    owner_type: OwnerPlural, owner_id: PositiveId, document_id: PositiveId,
    request: Request, connection: ReadConnection,
) -> Response:
    resource_type = OWNER_NAMES[owner_type]
    _refresh_pending_documents(resource_type, owner_id, request, connection, document_id)
    document = LinkedDocuments(connection, resolve_paperless_adapter(request)).download(
        resource_type, owner_id, document_id, refresh_queued_tasks=False
    )
    filename = quote(document["filename"], safe="")
    content_type = document["content_type"]
    media_type = content_type.split(";", 1)[0].strip().lower()
    disposition = "inline" if media_type in INLINE_CONTENT_TYPES else "attachment"
    return Response(
        content=document["content_blob"],
        media_type=content_type,
        headers={
            "Content-Disposition": f"{disposition}; filename*=UTF-8''{filename}",
            "X-Content-Type-Options": "nosniff",
        },
    )
