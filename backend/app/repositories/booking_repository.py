import sqlite3

from app.models.booking import Booking

BOOKING_COLUMNS = "id, user_id, event_id, tickets, total_price_paise, booked_at, status"


def decrement_event_seats(
    connection: sqlite3.Connection,
    *,
    event_id: int,
    tickets: int,
) -> bool:
    """
    Atomically decrement available_seats only when sufficient seats remain.

    Returns True if the event row was updated, False otherwise.
    """
    cursor = connection.execute(
        """
        UPDATE events
        SET available_seats = available_seats - ?
        WHERE id = ? AND available_seats >= ?
        """,
        (tickets, event_id, tickets),
    )
    return cursor.rowcount == 1


def insert_booking(
    connection: sqlite3.Connection,
    *,
    user_id: int,
    event_id: int,
    tickets: int,
    total_price_paise: int,
    status: str = "confirmed",
) -> Booking:
    """Insert a booking record inside the active transaction and return it."""
    cursor = connection.execute(
        """
        INSERT INTO bookings (user_id, event_id, tickets, total_price_paise, status)
        VALUES (?, ?, ?, ?, ?)
        """,
        (user_id, event_id, tickets, total_price_paise, status),
    )
    booking = get_booking_by_id(connection, cursor.lastrowid)
    if booking is None:
        raise RuntimeError("Newly created booking record could not be loaded")
    return booking


def get_booking_by_id(connection: sqlite3.Connection, booking_id: int) -> Booking | None:
    """Fetch a booking by primary key ID, or return None if not found."""
    row = connection.execute(
        f"SELECT {BOOKING_COLUMNS} FROM bookings WHERE id = ?",
        (booking_id,),
    ).fetchone()
    return Booking.from_row(row) if row is not None else None
