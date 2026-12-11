
import sqlite3

import pytest

from app.db.connection import get_connection
from app.db.init_db import initialize_database


def test_get_connection_creates_database(tmp_path):
    db_path = tmp_path / "test.db"

    connection = get_connection(db_path)

    assert db_path.exists()
    assert isinstance(connection, sqlite3.Connection)

    connection.close()


def test_connection_returns_rows_as_named_columns(tmp_path):
    db_path = tmp_path / "test.db"

    connection = get_connection(db_path)

    connection.execute("SELECT 1 AS number")
    row = connection.execute("SELECT 1 AS number").fetchone()

    assert row["number"] == 1

    connection.close()


def test_initialize_database_creates_required_tables(tmp_path):
    db_path = tmp_path / "test.db"

    initialize_database(db_path)

    connection = get_connection(db_path)

    cursor = connection.execute(
        """
        SELECT name
        FROM sqlite_master
        WHERE type = 'table'
        """
    )

    table_names = {row["name"] for row in cursor.fetchall()}

    assert {"users", "events", "bookings"}.issubset(table_names)

    connection.close()


def test_event_code_must_be_unique(tmp_path):
    db_path = tmp_path / "test.db"
    initialize_database(db_path)

    connection = get_connection(db_path)

    event_data = (
        "EVT001",
        "Tech Conference",
        "Nagpur",
        "conference",
        "2027-01-15T10:00:00",
        25000,
        100,
    )

    insert_query = """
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
    """

    connection.execute(insert_query, event_data)

    with pytest.raises(sqlite3.IntegrityError):
        connection.execute(insert_query, event_data)

    connection.close()
