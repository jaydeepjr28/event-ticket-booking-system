from dataclasses import dataclass
import sqlite3


@dataclass(frozen=True, slots=True)
class Booking:
    """Domain representation of a row in the bookings table."""

    id: int
    user_id: int
    event_id: int
    tickets: int
    total_price_paise: int
    booked_at: str
    status: str

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> "Booking":
        """Map a SQLite row to a Booking instance."""
        return cls(
            id=row["id"],
            user_id=row["user_id"],
            event_id=row["event_id"],
            tickets=row["tickets"],
            total_price_paise=row["total_price_paise"],
            booked_at=row["booked_at"],
            status=row["status"],
        )
