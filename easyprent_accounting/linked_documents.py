"""Linked document operations and Paperless orchestration."""

from __future__ import annotations

import base64
import binascii
from collections import OrderedDict
import sqlite3
from threading import Lock
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from .integrations.paperless import PaperlessAdapter, paperless_document_url

DocumentOwner = Literal["expense", "tenant", "lease"]


def _latest_paperless_credentials(connection: sqlite3.Connection) -> tuple[str, str]:
    row = connection.execute(
        """
        SELECT base_url, api_token
        FROM paperless_settings
        ORDER BY id DESC
        LIMIT 1
        """
    ).fetchone()
    if row is None:
        return "", ""
    return str(row["base_url"] or ""), str(row["api_token"] or "")


def _resolve_paperless_credentials(
    connection: sqlite3.Connection,
    paperless: PaperlessAdapter,
) -> tuple[str, str]:
    if getattr(paperless, "provides_credentials", False):
        base_url = str(getattr(paperless, "base_url", "") or "")
        if base_url:
            return base_url, "__suite_archive__"
        return "", ""
    return _latest_paperless_credentials(connection)


def get_paperless_status(
    connection: sqlite3.Connection, paperless: PaperlessAdapter
) -> dict:
    base_url, token = _resolve_paperless_credentials(connection, paperless)
    timestamp = datetime.now(UTC).replace(microsecond=0).isoformat()
    if base_url == "" or token == "":
        return {
            "configured": False,
            "reachable": False,
            "message": "Paperless ist nicht konfiguriert.",
            "checked_at": timestamp,
        }

    reachable, message = paperless.check_reachability(base_url, token)
    return {
        "configured": True,
        "reachable": reachable,
        "message": message,
        "checked_at": timestamp,
    }


MAX_DOCUMENT_SIZE = 15 * 1024 * 1024


@dataclass(frozen=True)
class _DocumentOwner:
    name: DocumentOwner
    table: str
    owner_table: str
    owner_field: str


_OWNERS: dict[DocumentOwner, _DocumentOwner] = {
    "expense": _DocumentOwner("expense", "expense_documents", "expense_items", "expense_id"),
    "tenant": _DocumentOwner("tenant", "tenant_documents", "tenants", "tenant_id"),
    "lease": _DocumentOwner("lease", "lease_documents", "leases", "lease_id"),
}

# Rotate a bounded lookup across requests so an offline first task cannot starve others.
MAX_TASK_LOOKUPS_PER_REQUEST = 1
_TASK_CURSOR_LIMIT = 1024
_task_cursor_lock = Lock()
_task_cursors: OrderedDict[tuple[DocumentOwner, int], int] = OrderedDict()


@dataclass(frozen=True, slots=True)
class TaskResolution:
    document_id: int
    task_id: str
    upload_status: Literal["paperless_uploaded", "paperless_error"]
    paperless_document_id: str | None = None
    paperless_reference_url: str | None = None
    upload_error: str | None = None


def _rotating_task_batch(
    owner: _DocumentOwner, resource_id: int, queued: list[sqlite3.Row]
) -> list[sqlite3.Row]:
    if not queued:
        return []
    key = (owner.name, resource_id)
    with _task_cursor_lock:
        after_id = _task_cursors.get(key, 0)
        first = next(
            (index for index, row in enumerate(queued) if int(row["id"]) > after_id), 0
        )
        selected = (queued[first:] + queued[:first])[:MAX_TASK_LOOKUPS_PER_REQUEST]
        _task_cursors[key] = int(selected[-1]["id"])
        _task_cursors.move_to_end(key)
        if len(_task_cursors) > _TASK_CURSOR_LIMIT:
            _task_cursors.popitem(last=False)
    return selected


def _owner(resource_type: DocumentOwner) -> _DocumentOwner:
    try:
        return _OWNERS[resource_type]
    except KeyError as error:
        raise ValueError(f"unsupported document resource: {resource_type}") from error


def _require_owner(
    connection: sqlite3.Connection,
    owner: _DocumentOwner,
    resource_id: int,
    *,
    editable: bool = False,
) -> None:
    columns = "id, is_archived" if owner.name == "expense" else "id"
    row = connection.execute(
        f"SELECT {columns} FROM {owner.owner_table} WHERE id = ?",
        (resource_id,),
    ).fetchone()
    if row is None:
        raise ValueError(f"{owner.name} not found")
    if editable and owner.name == "expense" and int(row["is_archived"] or 0):
        raise ValueError("archived expenses cannot be edited")


def _normalize_paperless_document_id(raw_value: object, field_name: str) -> str:
    normalized = str(raw_value or "").strip()
    if normalized == "":
        raise ValueError(f"{field_name} is required")
    if not normalized.isdigit():
        raise ValueError(f"{field_name} must be an integer string")
    return normalized


def _normalize_linked_documents_payload(payload: dict, base_url: str) -> list[dict]:
    documents = payload.get("documents")
    if not isinstance(documents, list) or len(documents) == 0:
        raise ValueError("documents must be a non-empty array")
    normalized_documents: list[dict] = []
    for index, document_payload in enumerate(documents):
        if not isinstance(document_payload, dict):
            raise ValueError(f"documents[{index}] must be an object")
        paperless_document_id = str(document_payload.get("paperless_document_id") or "").strip()
        if paperless_document_id != "":
            if base_url == "":
                raise ValueError("paperless_document_id requires configured Paperless settings")
            normalized_paperless_document_id = _normalize_paperless_document_id(
                paperless_document_id,
                f"documents[{index}].paperless_document_id",
            )
            filename = str(document_payload.get("filename") or "").strip()
            normalized_documents.append(
                {
                    "filename": filename or f"paperless-document-{normalized_paperless_document_id}",
                    "content_type": str(
                        document_payload.get("content_type") or "application/octet-stream"
                    ).strip(),
                    "content_blob": b"",
                    "skip_paperless_upload": True,
                    "paperless_document_id": normalized_paperless_document_id,
                    "paperless_task_id": None,
                    "paperless_reference_url": paperless_document_url(
                        base_url,
                        normalized_paperless_document_id,
                    ),
                    "upload_status": "paperless_linked",
                    "upload_error": None,
                }
            )
            continue
        filename = str(document_payload.get("filename") or "").strip()
        if filename == "":
            raise ValueError(f"documents[{index}].filename is required")
        if base_url == "":
            raise ValueError("Paperless configuration is required for file uploads")
        content_type = str(document_payload.get("content_type") or "application/octet-stream").strip()
        content_base64 = str(document_payload.get("content_base64") or "").strip()
        if content_base64 == "":
            raise ValueError(f"documents[{index}].content_base64 is required")
        try:
            content_blob = base64.b64decode(content_base64, validate=True)
        except (binascii.Error, ValueError) as error:
            raise ValueError(f"documents[{index}].content_base64 must be valid base64") from error
        if len(content_blob) == 0:
            raise ValueError(f"documents[{index}] is empty")
        if len(content_blob) > MAX_DOCUMENT_SIZE:
            raise ValueError(
                f"documents[{index}] exceeds max size of {MAX_DOCUMENT_SIZE} bytes"
            )
        normalized_documents.append(
            {
                "filename": filename,
                "content_type": content_type,
                "content_blob": content_blob,
                "skip_paperless_upload": False,
            }
        )
    return normalized_documents


def _document_rows(
    connection: sqlite3.Connection,
    owner: _DocumentOwner,
    resource_id: int,
    document_ids: list[int] | None = None,
) -> list[dict]:
    where = f"{owner.owner_field} = ?"
    parameters: list[int] = [resource_id]
    if document_ids is not None:
        if not document_ids:
            return []
        where += " AND id IN (" + ",".join("?" for _ in document_ids) + ")"
        parameters.extend(document_ids)
    rows = connection.execute(
        f"""
        SELECT id, {owner.owner_field} AS owner_id, filename, content_type,
               content_size, paperless_document_id, paperless_task_id,
               paperless_reference_url, upload_status, upload_error, created_at
        FROM {owner.table}
        WHERE {where}
        ORDER BY id
        """,
        parameters,
    ).fetchall()
    documents = []
    for row in rows:
        document = {
            "id": int(row["id"]),
            "filename": str(row["filename"]),
            "content_type": str(row["content_type"]),
            "content_size": int(row["content_size"]),
            "paperless_document_id": row["paperless_document_id"],
            "paperless_task_id": row["paperless_task_id"],
            "paperless_reference_url": row["paperless_reference_url"],
            "upload_status": str(row["upload_status"]),
            "upload_error": row["upload_error"],
            "created_at": row["created_at"],
        }
        if owner.name == "expense":
            document["expense_id"] = int(row["owner_id"])
        else:
            document["resource_type"] = owner.name
            document["resource_id"] = int(row["owner_id"])
        documents.append(document)
    return documents


def _list_response(
    connection: sqlite3.Connection,
    owner: _DocumentOwner,
    resource_id: int,
    document_ids: list[int] | None = None,
) -> dict:
    result = {"documents": _document_rows(connection, owner, resource_id, document_ids)}
    if owner.name == "expense":
        result["expense_id"] = resource_id
    else:
        result["resource_type"] = owner.name
        result["resource_id"] = resource_id
    return result


class LinkedDocuments:
    """Manage local links to expense, tenant, and lease documents."""

    def __init__(self, connection: sqlite3.Connection, paperless: PaperlessAdapter) -> None:
        self.connection = connection
        self.paperless = paperless

    def resolve_queued_tasks(
        self, resource_type: DocumentOwner, resource_id: int, document_id: int | None = None
    ) -> list[TaskResolution]:
        """Ask Paperless about one queued task without writing SQLite."""

        owner = _owner(resource_type)
        base_url, token = _resolve_paperless_credentials(self.connection, self.paperless)
        if not base_url or not token:
            return []
        where = f"{owner.owner_field} = ? AND upload_status = 'paperless_queued'"
        parameters = [resource_id]
        if document_id is not None:
            where += " AND id = ?"
            parameters.append(document_id)
        queued = self.connection.execute(
            f"SELECT id, paperless_task_id FROM {owner.table} WHERE {where} ORDER BY id",
            parameters,
        ).fetchall()
        candidates = queued[:1] if document_id is not None else _rotating_task_batch(
            owner, resource_id, queued
        )
        resolutions: list[TaskResolution] = []
        for row in candidates:
            task_id = str(row["paperless_task_id"] or "").strip()
            if not task_id:
                continue
            try:
                result = self.paperless.resolve_task(base_url, token, task_id)
            except ValueError:
                # A temporary Paperless failure leaves the task eligible for a later poll.
                continue
            status = result.get("upload_status")
            if status == "paperless_uploaded":
                try:
                    resolved_document_id = _normalize_paperless_document_id(
                        result.get("paperless_document_id"), "paperless_document_id"
                    )
                except ValueError:
                    resolutions.append(TaskResolution(
                        int(row["id"]), task_id, "paperless_error",
                        upload_error="Paperless-Auftrag abgeschlossen, aber Dokument-ID fehlt.",
                    ))
                    continue
                resolutions.append(TaskResolution(
                    int(row["id"]), task_id, "paperless_uploaded",
                    paperless_document_id=resolved_document_id,
                    paperless_reference_url=paperless_document_url(base_url, resolved_document_id),
                ))
            elif status == "paperless_error":
                resolutions.append(TaskResolution(
                    int(row["id"]), task_id, "paperless_error",
                    upload_error=str(result.get("upload_error") or "Paperless-Auftrag fehlgeschlagen."),
                ))
        return resolutions

    def apply_task_resolutions(
        self, resource_type: DocumentOwner, resource_id: int,
        resolutions: list[TaskResolution],
    ) -> None:
        """Persist terminal states inside the caller's short write transaction."""

        owner = _owner(resource_type)
        for resolved in resolutions:
            if resolved.upload_status == "paperless_uploaded":
                self.connection.execute(
                    f"""UPDATE {owner.table}
                        SET paperless_document_id = ?, paperless_reference_url = ?,
                            upload_status = 'paperless_uploaded', upload_error = NULL
                        WHERE id = ? AND {owner.owner_field} = ?
                          AND upload_status = 'paperless_queued' AND paperless_task_id = ?""",
                    (
                        resolved.paperless_document_id, resolved.paperless_reference_url,
                        resolved.document_id, resource_id, resolved.task_id,
                    ),
                )
            else:
                self.connection.execute(
                    f"""UPDATE {owner.table}
                        SET upload_status = 'paperless_error', upload_error = ?
                        WHERE id = ? AND {owner.owner_field} = ?
                          AND upload_status = 'paperless_queued' AND paperless_task_id = ?""",
                    (
                        resolved.upload_error or "Paperless-Auftrag fehlgeschlagen.",
                        resolved.document_id, resource_id, resolved.task_id,
                    ),
                )

    def _refresh_queued_tasks(
        self, owner: _DocumentOwner, resource_id: int, document_id: int | None = None
    ) -> None:
        resolutions = self.resolve_queued_tasks(owner.name, resource_id, document_id)
        self.apply_task_resolutions(owner.name, resource_id, resolutions)

    def list(
        self, resource_type: DocumentOwner, resource_id: int, *, refresh_queued_tasks: bool = True
    ) -> dict:
        owner = _owner(resource_type)
        _require_owner(self.connection, owner, resource_id)
        if refresh_queued_tasks:
            self._refresh_queued_tasks(owner, resource_id)
        return _list_response(self.connection, owner, resource_id)

    def prepare_add(
        self, resource_type: DocumentOwner, resource_id: int, payload: dict
    ) -> list[tuple[dict, dict]]:
        """Validate and upload documents before opening a write transaction."""

        owner = _owner(resource_type)
        _require_owner(self.connection, owner, resource_id, editable=True)
        base_url, token = _resolve_paperless_credentials(self.connection, self.paperless)
        normalized = _normalize_linked_documents_payload(payload, base_url)
        prepared = []
        for document in normalized:
            if document["skip_paperless_upload"]:
                paperless_result = document
            else:
                paperless_result = self.paperless.upload_document(
                    base_url,
                    token,
                    document["filename"],
                    document["content_type"],
                    document["content_blob"],
                )
                if (
                    paperless_result["paperless_document_id"] in (None, "")
                    and paperless_result["paperless_task_id"] in (None, "")
                ):
                    raise ValueError(
                        "document upload to Paperless failed: "
                        + str(paperless_result["upload_error"] or "unknown error")
                    )
            prepared.append((document, paperless_result))
        return prepared

    def persist_add(
        self, resource_type: DocumentOwner, resource_id: int,
        prepared: list[tuple[dict, dict]],
    ) -> dict:
        """Insert a prepared batch within the caller's write transaction."""

        owner = _owner(resource_type)
        _require_owner(self.connection, owner, resource_id, editable=True)
        created_ids = []
        timestamp = datetime.now(UTC).replace(microsecond=0).isoformat()
        for document, paperless_result in prepared:
            cursor = self.connection.execute(
                f"""
                INSERT INTO {owner.table} (
                    {owner.owner_field}, filename, content_type, content_size,
                    content_blob, paperless_document_id, paperless_task_id,
                    paperless_reference_url, upload_status, upload_error, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    resource_id,
                    document["filename"],
                    document["content_type"],
                    len(document["content_blob"]),
                    sqlite3.Binary(b""),
                    paperless_result["paperless_document_id"],
                    paperless_result["paperless_task_id"],
                    paperless_result["paperless_reference_url"],
                    paperless_result["upload_status"],
                    paperless_result["upload_error"],
                    timestamp,
                ),
            )
            created_ids.append(int(cursor.lastrowid))
        return _list_response(self.connection, owner, resource_id, created_ids)

    def add(self, resource_type: DocumentOwner, resource_id: int, payload: dict) -> dict:
        return self.persist_add(
            resource_type, resource_id,
            self.prepare_add(resource_type, resource_id, payload),
        )

    def delete(self, resource_type: DocumentOwner, resource_id: int, document_id: int) -> dict:
        owner = _owner(resource_type)
        _require_owner(self.connection, owner, resource_id, editable=True)
        row = self.connection.execute(
            f"SELECT id FROM {owner.table} "
            f"WHERE id = ? AND {owner.owner_field} = ?",
            (document_id, resource_id),
        ).fetchone()
        if row is None:
            raise ValueError(f"{owner.name} document not found")
        self.connection.execute(
            f"DELETE FROM {owner.table} "
            f"WHERE id = ? AND {owner.owner_field} = ?",
            (document_id, resource_id),
        )
        result = {"document_id": document_id, "deleted": True}
        if owner.name == "expense":
            result["expense_id"] = resource_id
        else:
            result["resource_type"] = owner.name
            result["resource_id"] = resource_id
        return result

    def download(
        self, resource_type: DocumentOwner, resource_id: int, document_id: int, *,
        refresh_queued_tasks: bool = True,
    ) -> dict:
        owner = _owner(resource_type)
        if owner.name != "expense":
            _require_owner(self.connection, owner, resource_id)
        if refresh_queued_tasks:
            self._refresh_queued_tasks(owner, resource_id, document_id)
        row = self.connection.execute(
            f"SELECT filename, content_type, content_blob, paperless_document_id "
            f"FROM {owner.table} WHERE id = ? AND {owner.owner_field} = ?",
            (document_id, resource_id),
        ).fetchone()
        if row is None:
            raise ValueError(f"{owner.name} document not found")
        content_blob = bytes(row["content_blob"])
        if content_blob:
            return {
                "filename": str(row["filename"]),
                "content_type": str(row["content_type"] or "application/octet-stream"),
                "content_blob": content_blob,
            }
        if row["paperless_document_id"] not in (None, ""):
            base_url, token = _resolve_paperless_credentials(self.connection, self.paperless)
            return self.paperless.download_document(
                base_url,
                token,
                str(row["paperless_document_id"]),
                str(row["filename"]),
            )
        raise ValueError(f"{owner.name} document has no downloadable content")
