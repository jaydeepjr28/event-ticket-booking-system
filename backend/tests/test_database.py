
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


def test_get_connection_creates_nested_parent_directories(tmp_path):
    db_path = tmp_path / "nested" / "db" / "tickets.db"

    connection = get_connection(db_path)

    assert db_path.parent.exists()
    assert db_path.exists()

    connection.close()


def test_get_connection_enables_foreign_keys(tmp_path):
    db_path = tmp_path / "test.db"

    connection = get_connection(db_path)
    row = connection.execute("PRAGMA foreign_keys").fetchone()

    assert row[0] == 1

    connection.close()


def test_required_tables_have_expected_columns(tmp_path):
    db_path = tmp_path / "test.db"
    initialize_database(db_path)

    connection = get_connection(db_path)

    def get_columns(table_name: str) -> set[str]:
        rows = connection.execute(f"PRAGMA table_info({table_name})").fetchall()
        return {row["name"] for row in rows}

    assert get_columns("users") == {
        "id",
        "name",
        "email",
        "password_hash",
        "role",
        "created_at",
    }
    assert get_columns("events") == {
        "id",
        "event_code",
        "name",
        "venue",
        "category",
        "event_datetime",
        "ticket_price_paise",
        "available_seats",
        "created_at",
    }
    assert get_columns("bookings") == {
        "id",
        "user_id",
        "event_id",
        "tickets",
        "total_price_paise",
        "booked_at",
        "status",
    }

    connection.close()


def test_user_email_must_be_unique_and_not_null(tmp_path):
    db_path = tmp_path / "test.db"
    initialize_database(db_path)

    connection = get_connection(db_path)

    insert_user = """
        INSERT INTO users (name, email, password_hash, role)
        VALUES (?, ?, ?, ?)
    """
    connection.execute(insert_user, ("Asha", "asha@example.com", "hash1", "user"))

    with pytest.raises(sqlite3.IntegrityError):
        connection.execute(insert_user, ("Asha Duplicate", "asha@example.com", "hash2", "admin"))

    with pytest.raises(sqlite3.IntegrityError):
        connection.execute(insert_user, ("No Email", None, "hash3", "user"))

    connection.close()


def test_user_role_must_be_valid(tmp_path):
    db_path = tmp_path / "test.db"
    initialize_database(db_path)

    connection = get_connection(db_path)

    insert_user = """
        INSERT INTO users (name, email, password_hash, role)
        VALUES (?, ?, ?, ?)
    """
    connection.execute(insert_user, ("Regular User", "user@example.com", "hash1", "user"))
    connection.execute(insert_user, ("Admin User", "admin@example.com", "hash2", "admin"))

    with pytest.raises(sqlite3.IntegrityError):
        connection.execute(insert_user, ("Invalid Role", "bad@example.com", "hash3", "superadmin"))

    connection.close()


def _create_sample_user_and_event(connection: sqlite3.Connection) -> tuple[int, int]:
    user_cursor = connection.execute(
        """
        INSERT INTO users (name, email, password_hash, role)
        VALUES (?, ?, ?, ?)
        """,
        ("Ravi", "ravi@example.com", "hashed_pw", "user"),
    )
    event_cursor = connection.execute(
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
        ("EVT100", "Music Night", "Pune", "concert", "2027-02-20T19:00:00", 50000, 120),
    )
    return user_cursor.lastrowid, event_cursor.lastrowid


def test_booking_enforces_foreign_keys(tmp_path):
    db_path = tmp_path / "test.db"
    initialize_database(db_path)

    connection = get_connection(db_path)
    user_id, event_id = _create_sample_user_and_event(connection)

    insert_booking = """
        INSERT INTO bookings (user_id, event_id, tickets, total_price_paise, status)
        VALUES (?, ?, ?, ?, ?)
    """

    with pytest.raises(sqlite3.IntegrityError):
        connection.execute(insert_booking, (9999, event_id, 2, 100000, "confirmed"))

    with pytest.raises(sqlite3.IntegrityError):
        connection.execute(insert_booking, (user_id, 9999, 2, 100000, "confirmed"))

    connection.execute(insert_booking, (user_id, event_id, 2, 100000, "confirmed"))
    row = connection.execute("SELECT user_id, event_id, tickets FROM bookings").fetchone()
    assert row["user_id"] == user_id
    assert row["event_id"] == event_id
    assert row["tickets"] == 2

    connection.close()


def test_event_available_seats_constraints(tmp_path):
    db_path = tmp_path / "test.db"
    initialize_database(db_path)

    connection = get_connection(db_path)

    insert_event = """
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

    # Valid seat counts: 0 (sold out) and positive integers
    connection.execute(
        insert_event,
        ("EVT_ZERO", "Sold Out Show", "Delhi", "theater", "2027-03-01T18:00:00", 15000, 0),
    )
    connection.execute(
        insert_event,
        ("EVT_POS", "Comedy Show", "Mumbai", "comedy", "2027-03-02T20:00:00", 20000, 50),
    )

    # Invalid negative seat count
    with pytest.raises(sqlite3.IntegrityError):
        connection.execute(
            insert_event,
            ("EVT_NEG", "Invalid Show", "Mumbai", "comedy", "2027-03-03T20:00:00", 20000, -1),
        )

    connection.close()


def test_booking_ticket_count_constraints(tmp_path):
    db_path = tmp_path / "test.db"
    initialize_database(db_path)

    connection = get_connection(db_path)
    user_id, event_id = _create_sample_user_and_event(connection)

    insert_booking = """
        INSERT INTO bookings (user_id, event_id, tickets, total_price_paise)
        VALUES (?, ?, ?, ?)
    """

    # Valid positive ticket count
    connection.execute(insert_booking, (user_id, event_id, 1, 50000))

    # Invalid zero and negative ticket counts
    with pytest.raises(sqlite3.IntegrityError):
        connection.execute(insert_booking, (user_id, event_id, 0, 0))

    with pytest.raises(sqlite3.IntegrityError):
        connection.execute(insert_booking, (user_id, event_id, -2, 50000))

    connection.close()


def test_booking_status_constraints(tmp_path):
    db_path = tmp_path / "test.db"
    initialize_database(db_path)

    connection = get_connection(db_path)
    user_id, event_id = _create_sample_user_and_event(connection)

    insert_booking = """
        INSERT INTO bookings (user_id, event_id, tickets, total_price_paise, status)
        VALUES (?, ?, ?, ?, ?)
    """

    connection.execute(insert_booking, (user_id, event_id, 1, 50000, "confirmed"))
    connection.execute(insert_booking, (user_id, event_id, 2, 100000, "cancelled"))

    statuses = [
        row["status"]
        for row in connection.execute("SELECT status FROM bookings ORDER BY id").fetchall()
    ]
    assert statuses == ["confirmed", "cancelled"]

    with pytest.raises(sqlite3.IntegrityError):
        connection.execute(insert_booking, (user_id, event_id, 1, 50000, "pending"))

    connection.close()


def test_repeated_initialize_database_is_safe_and_preserves_data(tmp_path):
    db_path = tmp_path / "test.db"
    initialize_database(db_path)

    connection = get_connection(db_path)
    with connection:
        user_id, event_id = _create_sample_user_and_event(connection)
        connection.execute(
            """
            INSERT INTO bookings (user_id, event_id, tickets, total_price_paise, status)
            VALUES (?, ?, ?, ?, ?)
            """,
            (user_id, event_id, 3, 150000, "confirmed"),
        )
    connection.close()

    # Re-running initialization must not fail or wipe existing rows.
    initialize_database(db_path)

    connection = get_connection(db_path)
    user_count = connection.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    event_count = connection.execute("SELECT COUNT(*) FROM events").fetchone()[0]
    booking_count = connection.execute("SELECT COUNT(*) FROM bookings").fetchone()[0]

    assert user_count == 1
    assert event_count == 1
    assert booking_count == 1

    connection.close()

