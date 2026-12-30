"""Request-scoped SQLite connections and application-owned write transactions."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path
import sqlite3
from typing import TYPE_CHECKING, Annotated, TypeVar

from fastapi import Depends, Request

from .activity_log import ActivityLog, describe_action
from .db import get_connection

if TYPE_CHECKING:
    from .config import AppConfig
    from .integrations.gnucash import GnuCashReader
    from .integrations.paperless import PaperlessAdapter


def resolve_app_config(request: Request) -> AppConfig:
    override = getattr(request.state, "easyprent_config", None)
    if override is not None:
        return override
    return request.app.state.config


def resolve_gnucash_reader(request: Request) -> GnuCashReader | None:
    if hasattr(request.state, "easyprent_gnucash_reader"):
        return request.state.easyprent_gnucash_reader
    return getattr(request.app.state, "gnucash_reader", None)


def resolve_paperless_adapter(request: Request) -> PaperlessAdapter:
    override = getattr(request.state, "easyprent_paperless", None)
    if override is not None:
        return override
    return request.app.state.paperless


_PATH_ENTITY_ID_KEYS = (
    "document_id",
    "booking_id",
    "expense_id",
    "reading_id",
    "meter_id",
    "lease_id",
    "tenant_id",
    "room_id",
    "unit_id",
    "building_id",
    "property_id",
    "settlement_id",
    "owner_id",
    "split_guid",
)


def _record_http_write(connection: sqlite3.Connection, request: Request) -> None:
    route = request.scope.get("route")
    action = getattr(route, "name", None) or f"{request.method.lower()}_{request.url.path}"
    entity_type, summary = describe_action(
        action,
        fallback_summary=f"{request.method} {request.url.path}",
    )
    path_params = dict(request.path_params)
    entity_id = next(
        (path_params[key] for key in _PATH_ENTITY_ID_KEYS if key in path_params),
        None,
    )
    ActivityLog(connection).record(
        source="http",
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        summary=summary,
        details={
            "method": request.method,
            "path": request.url.path,
            **({"path_params": path_params} if path_params else {}),
        },
    )


def get_read_connection(request: Request) -> Iterator[sqlite3.Connection]:
    """Open one connection for a synchronous HTTP use case and close it afterwards.

    FastAPI runs synchronous dependencies and endpoints in worker threads, which
    are not guaranteed to be the same thread. The connection is confined to one
    request, but SQLite's thread ownership check must therefore be disabled.
    """

    connection = get_connection(resolve_app_config(request).db_path, check_same_thread=False)
    try:
        yield connection
    finally:
        connection.close()


def get_write_connection(
    request: Request,
    connection: Annotated[sqlite3.Connection, Depends(get_read_connection, scope="function")],
) -> Iterator[sqlite3.Connection]:
    """Wrap one write use case in a single explicit transaction."""

    connection.execute("BEGIN")
    try:
        yield connection
        _record_http_write(connection, request)
        connection.commit()
    except BaseException:
        connection.rollback()
        raise


_Result = TypeVar("_Result")


def run_short_write_transaction(
    db_path: str | Path, operation: Callable[[sqlite3.Connection], _Result]
) -> _Result:
    """Run a write after slow external I/O, with no transaction during the I/O."""

    connection = get_connection(db_path, check_same_thread=False)
    try:
        connection.execute("BEGIN")
        try:
            result = operation(connection)
            connection.commit()
            return result
        except BaseException:
            connection.rollback()
            raise
    finally:
        connection.close()


ReadConnection = Annotated[
    sqlite3.Connection, Depends(get_read_connection, scope="function")
]
WriteConnection = Annotated[
    sqlite3.Connection, Depends(get_write_connection, scope="function")
]
