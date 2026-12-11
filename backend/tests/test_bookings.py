from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import secrets
import sqlite3
import threading

from fastapi.testclient import TestClient
import pytest

from app.db.connection import get_connection
from app.db.init_db import initialize_database
from app.main import app
from app.repositories import booking_repository
from app.services.auth_service import create_admin_user
from app.services.booking_service import book_tickets


@pytest.fixture
def booking_env(tmp_path, monkeypatch):
    """Configure an isolated temporary SQLite database and ephemeral JWT secret."""
    db_path = tmp_path / "bookings_test.db"
    jwt_secret = secrets.token_urlsafe(32)

    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("DATABASE_PATH", str(db_path))
    monkeypatch.setenv("JWT_SECRET_KEY", jwt_secret)
    monkeypatch.setenv("JWT_ALGORITHM", "HS256")
    monkeypatch.setenv("JWT_ACCESS_TOKEN_EXPIRE_MINUTES", "60")

    initialize_database(db_path)

    return {"db_path": db_path, "jwt_secret": jwt_secret}


@pytest.fixture
def client(booking_env):
    """TestClient bound to the FastAPI app using the isolated temporary database."""
    with TestClient(app) as test_client:
        yield test_client


def _auth_header(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _future_iso(days: int = 10) -> str:
    return (datetime.now(timezone.utc) + timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _past_iso(days: int = 2) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _register_and_login_user(
    client: TestClient,
    *,
    name: str,
    email: str,
) -> tuple[int, str]:
    password = secrets.token_urlsafe(12)
    reg = client.post(
        "/api/auth/register",
        json={"name": name, "email": email, "password": password},
    )
    assert reg.status_code == 201
    user_id = reg.json()["id"]

    login = client.post(
        "/api/auth/login",
        json={"email": email, "password": password},
    )
    assert login.status_code == 200
    return user_id, login.json()["access_token"]


@pytest.fixture
def user_auth(client) -> tuple[int, str]:
    return _register_and_login_user(
        client,
        name="Booker One",
        email="booker1@example.com",
    )


@pytest.fixture
def second_user_auth(client) -> tuple[int, str]:
    return _register_and_login_user(
        client,
        name="Booker Two",
        email="booker2@example.com",
    )


@pytest.fixture
def admin_token(client, booking_env) -> str:
    password = secrets.token_urlsafe(16)
    connection = get_connection(booking_env["db_path"])
    try:
        create_admin_user(
            connection,
            name="Admin Booker",
            email="admin@example.com",
            password=password,
        )
    finally:
        connection.close()

    login = client.post(
        "/api/auth/login",
        json={"email": "admin@example.com", "password": password},
    )
    assert login.status_code == 200
    return login.json()["access_token"]


def _create_event(
    client: TestClient,
    admin_token: str,
    *,
    event_code: str = "EVT-BOOK-1",
    event_datetime: str | None = None,
    ticket_price_paise: int = 25000,
    available_seats: int = 50,
) -> dict:
    response = client.post(
        "/api/events",
        json={
            "event_code": event_code,
            "name": "Live Concert",
            "venue": "Nagpur Arena",
            "category": "concert",
            "event_datetime": event_datetime or _future_iso(days=10),
            "ticket_price_paise": ticket_price_paise,
            "available_seats": available_seats,
        },
        headers=_auth_header(admin_token),
    )
    assert response.status_code == 201
    return response.json()


def _get_event_seats_from_db(db_path, event_id: int) -> int:
    connection = get_connection(db_path)
    try:
        row = connection.execute(
            "SELECT available_seats FROM events WHERE id = ?",
            (event_id,),
        ).fetchone()
        assert row is not None
        return row["available_seats"]
    finally:
        connection.close()


# --- POST /api/events/{event_id}/book ---


def test_authenticated_user_can_book_tickets_successfully(
    client, admin_token, user_auth, booking_env
):
    user_id, user_token = user_auth
    event = _create_event(
        client,
        admin_token,
        ticket_price_paise=35000,
        available_seats=20,
    )

    response = client.post(
        f"/api/events/{event['id']}/book",
        json={"tickets": 3},
        headers=_auth_header(user_token),
    )

    assert response.status_code == 201
    data = response.json()
    assert isinstance(data["id"], int)
    assert data["user_id"] == user_id
    assert data["event_id"] == event["id"]
    assert data["tickets"] == 3
    assert data["total_price_paise"] == 105000
    assert isinstance(data["total_price_paise"], int)
    assert data["status"] == "confirmed"
    assert isinstance(data["booked_at"], str) and len(data["booked_at"]) > 0

    # Verify DB state: available_seats decreased and booking persisted
    assert _get_event_seats_from_db(booking_env["db_path"], event["id"]) == 17

    connection = get_connection(booking_env["db_path"])
    try:
        row = connection.execute(
            "SELECT * FROM bookings WHERE id = ?",
            (data["id"],),
        ).fetchone()
    finally:
        connection.close()

    assert row is not None
    assert row["user_id"] == user_id
    assert row["event_id"] == event["id"]
    assert row["tickets"] == 3
    assert row["total_price_paise"] == 105000
    assert row["status"] == "confirmed"
    assert row["booked_at"] == data["booked_at"]


def test_booking_ignores_user_id_if_supplied_in_request_body(
    client, admin_token, user_auth, second_user_auth
):
    user_id, user_token = user_auth
    second_user_id, _ = second_user_auth
    event = _create_event(client, admin_token, available_seats=10)

    response = client.post(
        f"/api/events/{event['id']}/book",
        json={"tickets": 2, "user_id": second_user_id},
        headers=_auth_header(user_token),
    )

    assert response.status_code == 201
    assert response.json()["user_id"] == user_id


def test_unauthenticated_user_cannot_book_tickets(client, admin_token):
    event = _create_event(client, admin_token, available_seats=10)

    response = client.post(
        f"/api/events/{event['id']}/book",
        json={"tickets": 1},
    )
    assert response.status_code == 401


def test_booking_nonexistent_event_returns_404(client, user_auth):
    _, user_token = user_auth

    response = client.post(
        "/api/events/999999/book",
        json={"tickets": 1},
        headers=_auth_header(user_token),
    )
    assert response.status_code == 404


@pytest.mark.parametrize("invalid_tickets", [0, -1, -10, 1.5, 2.0, True, False, "2", None])
def test_booking_rejects_invalid_ticket_quantities_and_preserves_seats(
    client, admin_token, user_auth, booking_env, invalid_tickets
):
    _, user_token = user_auth
    event = _create_event(client, admin_token, available_seats=15)

    response = client.post(
        f"/api/events/{event['id']}/book",
        json={"tickets": invalid_tickets},
        headers=_auth_header(user_token),
    )

    assert response.status_code == 422
    assert _get_event_seats_from_db(booking_env["db_path"], event["id"]) == 15


def test_booking_exceeding_available_seats_returns_409_and_preserves_seats(
    client, admin_token, user_auth, booking_env
):
    _, user_token = user_auth
    event = _create_event(client, admin_token, available_seats=4)

    response = client.post(
        f"/api/events/{event['id']}/book",
        json={"tickets": 5},
        headers=_auth_header(user_token),
    )

    assert response.status_code == 409
    assert "detail" in response.json()
    assert _get_event_seats_from_db(booking_env["db_path"], event["id"]) == 4


def test_booking_past_event_is_rejected_with_409_and_preserves_seats(
    client, admin_token, user_auth, booking_env
):
    _, user_token = user_auth
    past_event = _create_event(
        client,
        admin_token,
        event_code="PAST-BOOK-1",
        event_datetime=_past_iso(days=1),
        available_seats=25,
    )

    response = client.post(
        f"/api/events/{past_event['id']}/book",
        json={"tickets": 2},
        headers=_auth_header(user_token),
    )

    assert response.status_code == 409
    assert "detail" in response.json()
    assert _get_event_seats_from_db(booking_env["db_path"], past_event["id"]) == 25


def test_two_users_can_book_independently_when_sufficient_seats_remain(
    client, admin_token, user_auth, second_user_auth, booking_env
):
    user1_id, user1_token = user_auth
    user2_id, user2_token = second_user_auth
    event = _create_event(client, admin_token, ticket_price_paise=10000, available_seats=10)

    r1 = client.post(
        f"/api/events/{event['id']}/book",
        json={"tickets": 4},
        headers=_auth_header(user1_token),
    )
    r2 = client.post(
        f"/api/events/{event['id']}/book",
        json={"tickets": 6},
        headers=_auth_header(user2_token),
    )

    assert r1.status_code == 201
    assert r1.json()["user_id"] == user1_id
    assert r1.json()["total_price_paise"] == 40000

    assert r2.status_code == 201
    assert r2.json()["user_id"] == user2_id
    assert r2.json()["total_price_paise"] == 60000

    assert _get_event_seats_from_db(booking_env["db_path"], event["id"]) == 0


def test_concurrent_bookings_cannot_oversell_available_seats(
    client, admin_token, booking_env
):
    initial_seats = 5
    num_concurrent_requests = 12
    event = _create_event(
        client,
        admin_token,
        event_code="RACE-001",
        ticket_price_paise=20000,
        available_seats=initial_seats,
    )

    user_tokens: list[str] = []
    for idx in range(num_concurrent_requests):
        _, token = _register_and_login_user(
            client,
            name=f"Concurrent User {idx}",
            email=f"concurrent{idx}@example.com",
        )
        user_tokens.append(token)

    barrier = threading.Barrier(num_concurrent_requests)

    def attempt_booking(token: str) -> int:
        thread_client = TestClient(app)
        barrier.wait()
        resp = thread_client.post(
            f"/api/events/{event['id']}/book",
            json={"tickets": 1},
            headers=_auth_header(token),
        )
        return resp.status_code

    with ThreadPoolExecutor(max_workers=num_concurrent_requests) as executor:
        status_codes = list(executor.map(attempt_booking, user_tokens))

    assert status_codes.count(201) == initial_seats
    assert status_codes.count(409) == num_concurrent_requests - initial_seats
    assert _get_event_seats_from_db(booking_env["db_path"], event["id"]) == 0

    connection = get_connection(booking_env["db_path"])
    try:
        summary = connection.execute(
            """
            SELECT COUNT(*) AS booking_count, COALESCE(SUM(tickets), 0) AS total_tickets
            FROM bookings
            WHERE event_id = ? AND status = 'confirmed'
            """,
            (event["id"],),
        ).fetchone()
    finally:
        connection.close()

    assert summary["booking_count"] == initial_seats
    assert summary["total_tickets"] == initial_seats


def test_concurrent_multi_ticket_bookings_preserve_non_negative_remainder(
    client, admin_token, booking_env
):
    initial_seats = 5
    tickets_per_request = 2
    num_requests = 6
    event = _create_event(
        client,
        admin_token,
        event_code="RACE-MULTI",
        ticket_price_paise=15000,
        available_seats=initial_seats,
    )

    user_tokens: list[str] = []
    for idx in range(num_requests):
        _, token = _register_and_login_user(
            client,
            name=f"Multi User {idx}",
            email=f"multi{idx}@example.com",
        )
        user_tokens.append(token)

    barrier = threading.Barrier(num_requests)

    def attempt_booking(token: str) -> int:
        thread_client = TestClient(app)
        barrier.wait()
        resp = thread_client.post(
            f"/api/events/{event['id']}/book",
            json={"tickets": tickets_per_request},
            headers=_auth_header(token),
        )
        return resp.status_code

    with ThreadPoolExecutor(max_workers=num_requests) as executor:
        status_codes = list(executor.map(attempt_booking, user_tokens))

    # 5 seats with requests of 2 -> at most 2 bookings succeed (4 tickets), 1 seat remains
    assert status_codes.count(201) == 2
    assert status_codes.count(409) == 4
    assert _get_event_seats_from_db(booking_env["db_path"], event["id"]) == 1


def test_booking_service_exception_during_insert_rolls_back_seat_decrement(
    client, admin_token, user_auth, booking_env, monkeypatch
):
    user_id, _ = user_auth
    event = _create_event(
        client,
        admin_token,
        event_code="ROLLBACK-PY",
        available_seats=9,
    )

    def raise_insert_error(*args, **kwargs):
        raise RuntimeError("Simulated unexpected booking write error")

    monkeypatch.setattr(booking_repository, "insert_booking", raise_insert_error)

    connection = get_connection(booking_env["db_path"])
    try:
        with pytest.raises(RuntimeError, match="Simulated unexpected booking write error"):
            book_tickets(
                connection,
                event_id=event["id"],
                user_id=user_id,
                tickets=3,
            )
    finally:
        connection.close()

    assert _get_event_seats_from_db(booking_env["db_path"], event["id"]) == 9


def test_booking_insertion_failure_rolls_back_seat_decrement(
    client, admin_token, user_auth, booking_env
):
    _, user_token = user_auth
    event = _create_event(
        client,
        admin_token,
        event_code="ROLLBACK-01",
        available_seats=12,
    )

    # Simulate an INSERT failure inside SQLite after seat decrement has run.
    connection = get_connection(booking_env["db_path"])
    try:
        with connection:
            connection.execute(
                """
                CREATE TRIGGER fail_booking_insert
                BEFORE INSERT ON bookings
                BEGIN
                    SELECT RAISE(ABORT, 'Simulated booking insert failure');
                END;
                """
            )
    finally:
        connection.close()

    with pytest.raises(sqlite3.DatabaseError):
        client.post(
            f"/api/events/{event['id']}/book",
            json={"tickets": 4},
            headers=_auth_header(user_token),
        )

    # Seat decrement MUST be rolled back; no booking row may exist.
    assert _get_event_seats_from_db(booking_env["db_path"], event["id"]) == 12

    connection = get_connection(booking_env["db_path"])
    try:
        booking_count = connection.execute(
            "SELECT COUNT(*) FROM bookings WHERE event_id = ?",
            (event["id"],),
        ).fetchone()[0]
    finally:
        connection.close()

    assert booking_count == 0


# --- POST /api/events/{event_id}/add-seats ---


def test_admin_can_add_seats_successfully(client, admin_token, booking_env):
    event = _create_event(client, admin_token, event_code="ADD-001", available_seats=30)

    response = client.post(
        f"/api/events/{event['id']}/add-seats",
        json={"seats": 50},
        headers=_auth_header(admin_token),
    )

    assert response.status_code == 200
    data = response.json()
    assert data["id"] == event["id"]
    assert data["available_seats"] == 80
    assert _get_event_seats_from_db(booking_env["db_path"], event["id"]) == 80


def test_normal_user_cannot_add_seats_receives_403(
    client, admin_token, user_auth, booking_env
):
    _, user_token = user_auth
    event = _create_event(client, admin_token, event_code="ADD-403", available_seats=30)

    response = client.post(
        f"/api/events/{event['id']}/add-seats",
        json={"seats": 10},
        headers=_auth_header(user_token),
    )

    assert response.status_code == 403
    assert _get_event_seats_from_db(booking_env["db_path"], event["id"]) == 30


def test_unauthenticated_user_cannot_add_seats_receives_401(
    client, admin_token, booking_env
):
    event = _create_event(client, admin_token, event_code="ADD-401", available_seats=30)

    response = client.post(
        f"/api/events/{event['id']}/add-seats",
        json={"seats": 10},
    )

    assert response.status_code == 401
    assert _get_event_seats_from_db(booking_env["db_path"], event["id"]) == 30


def test_add_seats_nonexistent_event_returns_404(client, admin_token):
    response = client.post(
        "/api/events/999999/add-seats",
        json={"seats": 25},
        headers=_auth_header(admin_token),
    )
    assert response.status_code == 404


@pytest.mark.parametrize("invalid_seats", [0, -1, -50, 5.5, 10.0, True, False, "10", None])
def test_add_seats_rejects_invalid_quantities_and_preserves_seats(
    client, admin_token, booking_env, invalid_seats
):
    event = _create_event(client, admin_token, event_code="ADD-422", available_seats=20)

    response = client.post(
        f"/api/events/{event['id']}/add-seats",
        json={"seats": invalid_seats},
        headers=_auth_header(admin_token),
    )

    assert response.status_code == 422
    assert _get_event_seats_from_db(booking_env["db_path"], event["id"]) == 20
