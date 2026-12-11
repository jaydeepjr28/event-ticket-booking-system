from datetime import date, datetime, timezone
import sqlite3

from app.models.event import Event
from app.repositories import event_repository
from app.repositories.event_repository import (
    DuplicateEventCodeError,
    EventDeletionConflictError,
)
from app.schemas.event import AddSeatsRequest, EventCreateRequest, EventUpdateRequest


class EventNotFoundError(Exception):
    """Raised when a requested event does not exist."""


class EventCodeConflictError(Exception):
    """Raised when an event code conflicts with an existing event."""


class EventHasBookingsError(Exception):
    """Raised when an event cannot be deleted because bookings reference it."""


class InvalidSearchFilterError(Exception):
    """Raised when search query date or price filter parameters are invalid."""


def to_utc_iso(value: datetime) -> str:
    """Normalize a naive or timezone-aware datetime to a canonical UTC ISO 8601 string."""
    utc_dt = (
        value.replace(tzinfo=timezone.utc)
        if value.tzinfo is None
        else value.astimezone(timezone.utc)
    )
    return utc_dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_search_datetime_bound(raw_value: str, *, is_end: bool) -> str:
    stripped = raw_value.strip()
    if not stripped:
        raise InvalidSearchFilterError("Date filter must not be empty")

    # Treat YYYY-MM-DD date-only bounds as inclusive start/end of that UTC day.
    if len(stripped) == 10 and "T" not in stripped and " " not in stripped:
        try:
            parsed_date = date.fromisoformat(stripped)
        except ValueError as exc:
            raise InvalidSearchFilterError(f"Invalid ISO date format: {raw_value}") from exc
        suffix = "T23:59:59Z" if is_end else "T00:00:00Z"
        return f"{parsed_date.isoformat()}{suffix}"

    try:
        parsed_dt = datetime.fromisoformat(stripped)
    except ValueError as exc:
        raise InvalidSearchFilterError(f"Invalid ISO datetime format: {raw_value}") from exc
    return to_utc_iso(parsed_dt)


def _normalize_optional_filter(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    return stripped or None


def create_event(connection: sqlite3.Connection, payload: EventCreateRequest) -> Event:
    """Create a new event after verifying event_code uniqueness."""
    if event_repository.get_event_by_code(connection, payload.event_code) is not None:
        raise EventCodeConflictError(f"Event code '{payload.event_code}' already exists")

    try:
        return event_repository.create_event(
            connection,
            event_code=payload.event_code,
            name=payload.name,
            venue=payload.venue,
            category=payload.category,
            event_datetime=to_utc_iso(payload.event_datetime),
            ticket_price_paise=payload.ticket_price_paise,
            available_seats=payload.available_seats,
        )
    except DuplicateEventCodeError as exc:
        raise EventCodeConflictError(f"Event code '{payload.event_code}' already exists") from exc


def list_upcoming_events(connection: sqlite3.Connection) -> list[Event]:
    """Return all upcoming events relative to the current UTC timestamp."""
    now_utc_iso = to_utc_iso(datetime.now(timezone.utc))
    return event_repository.list_upcoming_events(connection, current_utc_iso=now_utc_iso)


def search_events(
    connection: sqlite3.Connection,
    *,
    name: str | None = None,
    venue: str | None = None,
    category: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    min_price_paise: int | None = None,
    max_price_paise: int | None = None,
) -> list[Event]:
    """Validate search filter ranges and query matching events."""
    if (
        min_price_paise is not None
        and max_price_paise is not None
        and min_price_paise > max_price_paise
    ):
        raise InvalidSearchFilterError(
            "min_price_paise cannot be greater than max_price_paise"
        )

    start_utc_iso = (
        _parse_search_datetime_bound(start_date, is_end=False)
        if start_date is not None
        else None
    )
    end_utc_iso = (
        _parse_search_datetime_bound(end_date, is_end=True)
        if end_date is not None
        else None
    )

    if start_utc_iso is not None and end_utc_iso is not None and start_utc_iso > end_utc_iso:
        raise InvalidSearchFilterError("start_date cannot be after end_date")

    return event_repository.search_events(
        connection,
        name=_normalize_optional_filter(name),
        venue=_normalize_optional_filter(venue),
        category=_normalize_optional_filter(category),
        start_utc_iso=start_utc_iso,
        end_utc_iso=end_utc_iso,
        min_price_paise=min_price_paise,
        max_price_paise=max_price_paise,
    )


def update_event(
    connection: sqlite3.Connection,
    event_id: int,
    payload: EventUpdateRequest,
) -> Event:
    """Update only the fields provided in the request, preserving omitted fields."""
    existing = event_repository.get_event_by_id(connection, event_id)
    if existing is None:
        raise EventNotFoundError(f"Event {event_id} not found")

    provided = payload.model_fields_set
    new_event_code = payload.event_code if "event_code" in provided else existing.event_code
    new_name = payload.name if "name" in provided else existing.name
    new_venue = payload.venue if "venue" in provided else existing.venue
    new_category = payload.category if "category" in provided else existing.category
    new_datetime = (
        to_utc_iso(payload.event_datetime)
        if "event_datetime" in provided and payload.event_datetime is not None
        else existing.event_datetime
    )
    new_price = (
        payload.ticket_price_paise
        if "ticket_price_paise" in provided and payload.ticket_price_paise is not None
        else existing.ticket_price_paise
    )
    new_seats = (
        payload.available_seats
        if "available_seats" in provided and payload.available_seats is not None
        else existing.available_seats
    )

    if new_event_code != existing.event_code:
        conflict = event_repository.get_event_by_code(connection, new_event_code)
        if conflict is not None and conflict.id != event_id:
            raise EventCodeConflictError(f"Event code '{new_event_code}' already exists")

    try:
        updated = event_repository.update_event(
            connection,
            event_id,
            event_code=new_event_code,
            name=new_name,
            venue=new_venue,
            category=new_category,
            event_datetime=new_datetime,
            ticket_price_paise=new_price,
            available_seats=new_seats,
        )
    except DuplicateEventCodeError as exc:
        raise EventCodeConflictError(f"Event code '{new_event_code}' already exists") from exc

    if updated is None:
        raise EventNotFoundError(f"Event {event_id} not found")
    return updated


def delete_event(connection: sqlite3.Connection, event_id: int) -> None:
    """Delete an event if it exists and has no referencing booking records."""
    existing = event_repository.get_event_by_id(connection, event_id)
    if existing is None:
        raise EventNotFoundError(f"Event {event_id} not found")

    try:
        deleted = event_repository.delete_event(connection, event_id)
    except EventDeletionConflictError as exc:
        raise EventHasBookingsError(
            "Cannot delete event because existing bookings reference it"
        ) from exc

    if not deleted:
        raise EventNotFoundError(f"Event {event_id} not found")


def add_seats(
    connection: sqlite3.Connection,
    event_id: int,
    payload: AddSeatsRequest,
) -> Event:
    """Increase an event's available seat count or raise EventNotFoundError."""
    updated = event_repository.add_seats(connection, event_id, seats=payload.seats)
    if updated is None:
        raise EventNotFoundError(f"Event {event_id} not found")
    return updated
