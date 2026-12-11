from datetime import datetime, timezone
import sqlite3

from app.db.transaction import immediate_transaction
from app.models.booking import Booking
from app.repositories import booking_repository, event_repository


class BookingEventNotFoundError(Exception):
    """Raised when attempting to book tickets for a nonexistent event."""


class EventAlreadyStartedError(Exception):
    """Raised when attempting to book tickets for an event that has started."""


class InsufficientSeatsError(Exception):
    """Raised when requested tickets exceed available seats."""


def _parse_utc_datetime(raw_datetime: str) -> datetime:
    parsed = datetime.fromisoformat(raw_datetime)
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def book_tickets(
    connection: sqlite3.Connection,
    *,
    event_id: int,
    user_id: int,
    tickets: int,
) -> Booking:
    """
    Atomically reserve seats and record a confirmed booking in a single transaction.

    Uses BEGIN IMMEDIATE so concurrent booking requests serialize writes and
    SQLite enforces seat availability atomically without overselling.
    """
    with immediate_transaction(connection):
        event = event_repository.get_event_by_id(connection, event_id)
        if event is None:
            raise BookingEventNotFoundError(f"Event {event_id} not found")

        if _parse_utc_datetime(event.event_datetime) <= datetime.now(timezone.utc):
            raise EventAlreadyStartedError(
                "Cannot book tickets for an event that has already started"
            )

        if not booking_repository.decrement_event_seats(
            connection,
            event_id=event_id,
            tickets=tickets,
        ):
            raise InsufficientSeatsError(
                "Requested number of tickets exceeds available seats"
            )

        total_price_paise = event.ticket_price_paise * tickets
        return booking_repository.insert_booking(
            connection,
            user_id=user_id,
            event_id=event_id,
            tickets=tickets,
            total_price_paise=total_price_paise,
            status="confirmed",
        )
