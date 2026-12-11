from datetime import datetime, timezone
import sqlite3

from app.db.transaction import immediate_transaction
from app.models.booking import Booking, BookingHistoryItem
from app.repositories import booking_repository, event_repository


class BookingEventNotFoundError(Exception):
    """Raised when attempting to book tickets for a nonexistent event."""


class BookingNotFoundError(Exception):
    """Raised when a requested booking does not exist."""


class BookingOwnershipError(Exception):
    """Raised when a user attempts to act on another user's booking."""


class BookingAlreadyCancelledError(Exception):
    """Raised when attempting to cancel a booking that is already cancelled."""


class EventAlreadyStartedError(Exception):
    """Raised when attempting to book or cancel tickets for a started event."""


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


def get_user_bookings(
    connection: sqlite3.Connection,
    *,
    user_id: int,
) -> list[BookingHistoryItem]:
    """Retrieve booking history for the authenticated user."""
    return booking_repository.list_user_bookings(connection, user_id)


def cancel_booking(
    connection: sqlite3.Connection,
    *,
    booking_id: int,
    user_id: int,
) -> Booking:
    """
    Atomically cancel a user's confirmed booking and restore its seats to the event.

    Uses BEGIN IMMEDIATE to serialize concurrent cancellation attempts and prevent
    duplicate seat restoration.
    """
    with immediate_transaction(connection):
        booking = booking_repository.get_booking_by_id(connection, booking_id)
        if booking is None:
            raise BookingNotFoundError(f"Booking {booking_id} not found")

        if booking.user_id != user_id:
            raise BookingOwnershipError("You do not have permission to cancel this booking")

        if booking.status != "confirmed":
            raise BookingAlreadyCancelledError("Booking is already cancelled")

        event = event_repository.get_event_by_id(connection, booking.event_id)
        if event is None:
            raise BookingEventNotFoundError(f"Event {booking.event_id} not found")

        if _parse_utc_datetime(event.event_datetime) <= datetime.now(timezone.utc):
            raise EventAlreadyStartedError(
                "Cannot cancel booking for an event that has already started"
            )

        if not booking_repository.cancel_confirmed_booking(
            connection,
            booking_id=booking_id,
            user_id=user_id,
        ):
            raise BookingAlreadyCancelledError("Booking is already cancelled")

        if not booking_repository.restore_event_seats(
            connection,
            event_id=booking.event_id,
            tickets=booking.tickets,
        ):
            raise RuntimeError(f"Failed to restore seats for event {booking.event_id}")

        updated_booking = booking_repository.get_booking_by_id(connection, booking_id)
        if updated_booking is None:
            raise RuntimeError("Updated booking record could not be loaded")
        return updated_booking
