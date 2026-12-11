from dataclasses import dataclass
import sqlite3


@dataclass(frozen=True, slots=True)
class Event:
    """Domain representation of a row in the events table."""

    id: int
    event_code: str
    name: str
    venue: str
    category: str
    event_datetime: str
    ticket_price_paise: int
    available_seats: int
    created_at: str

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> "Event":
        """Map a SQLite row to an Event instance."""
        return cls(
            id=row["id"],
            event_code=row["event_code"],
            name=row["name"],
            venue=row["venue"],
            category=row["category"],
            event_datetime=row["event_datetime"],
            ticket_price_paise=row["ticket_price_paise"],
            available_seats=row["available_seats"],
            created_at=row["created_at"],
        )
