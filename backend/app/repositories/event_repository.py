import sqlite3
from typing import Any

from app.db.transaction import immediate_transaction
from app.models.event import Event

EVENT_COLUMNS = (
    "id, event_code, name, venue, category, event_datetime, "
    "ticket_price_paise, available_seats, created_at"
)


class DuplicateEventCodeError(Exception):
    """Raised when an event_code violates the unique constraint."""


class EventDeletionConflictError(Exception):
    """Raised when deleting an event is blocked by referencing bookings."""


def _escape_like_term(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped.lower()}%"


def create_event(
    connection: sqlite3.Connection,
    *,
    event_code: str,
    name: str,
    venue: str,
    category: str,
    event_datetime: str,
    ticket_price_paise: int,
    available_seats: int,
) -> Event:
    """Insert a new event into SQLite and return the created Event."""
    try:
        with connection:
            cursor = connection.execute(
                """
                INSERT INTO events (
                    event_code,
                    name,
                    venue,
                    category,
                    event_datetime,
                    ticket_price_paise,
                    available_seats
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event_code,
                    name,
                    venue,
                    category,
                    event_datetime,
                    ticket_price_paise,
                    available_seats,
                ),
            )
    except sqlite3.IntegrityError as exc:
        if "events.event_code" in str(exc) or "UNIQUE constraint failed" in str(exc):
            raise DuplicateEventCodeError(f"Event code already exists: {event_code}") from exc
        raise

    created_event = get_event_by_id(connection, cursor.lastrowid)
    if created_event is None:
        raise RuntimeError("Newly created event record could not be loaded")
    return created_event


def get_event_by_id(connection: sqlite3.Connection, event_id: int) -> Event | None:
    """Fetch an event by primary key ID, or return None if not found."""
    row = connection.execute(
        f"SELECT {EVENT_COLUMNS} FROM events WHERE id = ?",
        (event_id,),
    ).fetchone()
    return Event.from_row(row) if row is not None else None


def get_event_by_code(connection: sqlite3.Connection, event_code: str) -> Event | None:
    """Fetch an event by unique event_code, or return None if not found."""
    row = connection.execute(
        f"SELECT {EVENT_COLUMNS} FROM events WHERE event_code = ?",
        (event_code,),
    ).fetchone()
    return Event.from_row(row) if row is not None else None


def list_upcoming_events(connection: sqlite3.Connection, *, current_utc_iso: str) -> list[Event]:
    """Return events whose start date/time has not yet passed, ordered chronologically."""
    rows = connection.execute(
        f"""
        SELECT {EVENT_COLUMNS}
        FROM events
        WHERE event_datetime >= ?
        ORDER BY event_datetime ASC, id ASC
        """,
        (current_utc_iso,),
    ).fetchall()
    return [Event.from_row(row) for row in rows]


def search_events(
    connection: sqlite3.Connection,
    *,
    name: str | None = None,
    venue: str | None = None,
    category: str | None = None,
    start_utc_iso: str | None = None,
    end_utc_iso: str | None = None,
    min_price_paise: int | None = None,
    max_price_paise: int | None = None,
) -> list[Event]:
    """Query events using optional parameterized filters."""
    clauses: list[str] = []
    params: list[Any] = []

    for column_name, text_value in (("name", name), ("venue", venue), ("category", category)):
        if text_value is not None:
            clauses.append(f"LOWER({column_name}) LIKE ? ESCAPE '\\'")
            params.append(_escape_like_term(text_value))

    if start_utc_iso is not None:
        clauses.append("event_datetime >= ?")
        params.append(start_utc_iso)

    if end_utc_iso is not None:
        clauses.append("event_datetime <= ?")
        params.append(end_utc_iso)

    if min_price_paise is not None:
        clauses.append("ticket_price_paise >= ?")
        params.append(min_price_paise)

    if max_price_paise is not None:
        clauses.append("ticket_price_paise <= ?")
        params.append(max_price_paise)

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    query = f"""
        SELECT {EVENT_COLUMNS}
        FROM events
        {where_sql}
        ORDER BY event_datetime ASC, id ASC
    """
    rows = connection.execute(query, params).fetchall()
    return [Event.from_row(row) for row in rows]


def update_event(
    connection: sqlite3.Connection,
    event_id: int,
    *,
    event_code: str,
    name: str,
    venue: str,
    category: str,
    event_datetime: str,
    ticket_price_paise: int,
    available_seats: int,
) -> Event | None:
    """Update an existing event in SQLite and return the updated Event."""
    try:
        with connection:
            cursor = connection.execute(
                """
                UPDATE events
                SET
                    event_code = ?,
                    name = ?,
                    venue = ?,
                    category = ?,
                    event_datetime = ?,
                    ticket_price_paise = ?,
                    available_seats = ?
                WHERE id = ?
                """,
                (
                    event_code,
                    name,
                    venue,
                    category,
                    event_datetime,
                    ticket_price_paise,
                    available_seats,
                    event_id,
                ),
            )
    except sqlite3.IntegrityError as exc:
        if "events.event_code" in str(exc) or "UNIQUE constraint failed" in str(exc):
            raise DuplicateEventCodeError(f"Event code already exists: {event_code}") from exc
        raise

    if cursor.rowcount == 0:
        return None
    return get_event_by_id(connection, event_id)


def delete_event(connection: sqlite3.Connection, event_id: int) -> bool:
    """Delete an event by ID unless referencing bookings prevent deletion."""
    try:
        with connection:
            cursor = connection.execute(
                "DELETE FROM events WHERE id = ?",
                (event_id,),
            )
    except sqlite3.IntegrityError as exc:
        if "FOREIGN KEY constraint failed" in str(exc):
            raise EventDeletionConflictError(
                "Cannot delete event with existing bookings"
            ) from exc
        raise

    return cursor.rowcount > 0


def add_seats(
    connection: sqlite3.Connection,
    event_id: int,
    *,
    seats: int,
) -> Event | None:
    """Atomically add seats to an event inside an immediate write transaction."""
    with immediate_transaction(connection):
        cursor = connection.execute(
            """
            UPDATE events
            SET available_seats = available_seats + ?
            WHERE id = ?
            """,
            (seats, event_id),
        )
        if cursor.rowcount == 0:
            return None
        return get_event_by_id(connection, event_id)
