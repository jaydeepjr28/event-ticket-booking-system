from pathlib import Path

from app.db.connection import get_connection

USERS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'user' CHECK (role IN ('user', 'admin')),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""

EVENTS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_code TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    venue TEXT NOT NULL,
    category TEXT NOT NULL,
    event_datetime TEXT NOT NULL,
    ticket_price_paise INTEGER NOT NULL CHECK (ticket_price_paise >= 0),
    available_seats INTEGER NOT NULL CHECK (available_seats >= 0),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""

BOOKINGS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS bookings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    event_id INTEGER NOT NULL,
    tickets INTEGER NOT NULL CHECK (tickets > 0),
    total_price_paise INTEGER NOT NULL CHECK (total_price_paise >= 0),
    booked_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    status TEXT NOT NULL DEFAULT 'confirmed' CHECK (status IN ('confirmed', 'cancelled')),
    FOREIGN KEY (user_id) REFERENCES users (id),
    FOREIGN KEY (event_id) REFERENCES events (id)
);
"""

SCHEMA_STATEMENTS = (
    USERS_TABLE_SQL,
    EVENTS_TABLE_SQL,
    BOOKINGS_TABLE_SQL,
)


def initialize_database(db_path: str | Path) -> None:
    """
    Initialize the SQLite database schema if it does not already exist.

    Args:
        db_path: Location of the SQLite database file.
    """
    connection = get_connection(db_path)
    try:
        with connection:
            for statement in SCHEMA_STATEMENTS:
                connection.execute(statement)
    finally:
        connection.close()
