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
from app.services.booking_service import cancel_booking


@pytest.fixture
def mgmt_env(tmp_path, monkeypatch):
    """Configure an isolated temporary SQLite database and ephemeral JWT secret."""
    db_path = tmp_path / "booking_mgmt_test.db"
    jwt_secret = secrets.token_urlsafe(32)

    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("DATABASE_PATH", str(db_path))
    monkeypatch.setenv("JWT_SECRET_KEY", jwt_secret)
    monkeypatch.setenv("JWT_ALGORITHM", "HS256")
    monkeypatch.setenv("JWT_ACCESS_TOKEN_EXPIRE_MINUTES", "60")

    initialize_database(db_path)

    return {"db_path": db_path, "jwt_secret": jwt_secret}


@pytest.fixture
def client(mgmt_env):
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
def user1_auth(client) -> tuple[int, str]:
    return _register_and_login_user(
        client,
        name="User One",
        email="user1@example.com",
    )


@pytest.fixture
def user2_auth(client) -> tuple[int, str]:
    return _register_and_login_user(
        client,
        name="User Two",
        email="user2@example.com",
    )


@pytest.fixture
def admin_token(client, mgmt_env) -> str:
    password = secrets.token_urlsafe(16)
    connection = get_connection(mgmt_env["db_path"])
    try:
        create_admin_user(
            connection,
            name="Admin User",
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
    event_code: str = "EVT-MGMT-1",
    name: str = "Tech Expo",
    venue: str = "Pune Expo Hall",
    category: str = "conference",
    event_datetime: str | None = None,
    ticket_price_paise: int = 30000,
    available_seats: int = 100,
) -> dict:
    response = client.post(
        "/api/events",
        json={
            "event_code": event_code,
            "name": name,
            "venue": venue,
            "category": category,
            "event_datetime": event_datetime or _future_iso(days=15),
            "ticket_price_paise": ticket_price_paise,
            "available_seats": available_seats,
        },
        headers=_auth_header(admin_token),
    )
    assert response.status_code == 201
    return response.json()


def _book_tickets(
    client: TestClient,
    user_token: str,
    *,
    event_id: int,
    tickets: int,
) -> dict:
    response = client.post(
        f"/api/events/{event_id}/book",
        json={"tickets": tickets},
        headers=_auth_header(user_token),
    )
    assert response.status_code == 201
    return response.json()


def _get_event_seats(db_path, event_id: int) -> int:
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


def _get_booking_status(db_path, booking_id: int) -> str:
    connection = get_connection(db_path)
    try:
        row = connection.execute(
            "SELECT status FROM bookings WHERE id = ?",
            (booking_id,),
        ).fetchone()
        assert row is not None
        return row["status"]
    finally:
        connection.close()


# --- GET /api/bookings/me ---


def test_authenticated_user_receives_own_bookings_with_event_details(
    client, admin_token, user1_auth, user2_auth
):
    _, user1_token = user1_auth
    _, user2_token = user2_auth

    event = _create_event(
        client,
        admin_token,
        event_code="HIST-001",
        name="Symphony Night",
        venue="Mumbai Opera",
        ticket_price_paise=45000,
        available_seats=50,
    )
    other_event = _create_event(
        client,
        admin_token,
        event_code="HIST-002",
        name="Other Event",
        venue="Delhi Hall",
        ticket_price_paise=20000,
        available_seats=50,
    )

    b1 = _book_tickets(client, user1_token, event_id=event["id"], tickets=2)
    _book_tickets(client, user2_token, event_id=other_event["id"], tickets=3)

    response = client.get("/api/bookings/me", headers=_auth_header(user1_token))

    assert response.status_code == 200
    items = response.json()
    assert len(items) == 1
    item = items[0]
    assert item["id"] == b1["id"]
    assert item["event_id"] == event["id"]
    assert item["event_name"] == "Symphony Night"
    assert item["event_code"] == "HIST-001"
    assert item["venue"] == "Mumbai Opera"
    assert item["event_datetime"] == event["event_datetime"]
    assert item["tickets"] == 2
    assert item["total_price_paise"] == 90000
    assert item["booked_at"] == b1["booked_at"]
    assert item["status"] == "confirmed"


def test_booking_history_ignores_user_id_query_param_for_ownership(
    client, admin_token, user1_auth, user2_auth
):
    _, user1_token = user1_auth
    user2_id, user2_token = user2_auth

    event = _create_event(client, admin_token, event_code="OWN-Q", available_seats=30)
    _book_tickets(client, user2_token, event_id=event["id"], tickets=1)

    response = client.get(
        "/api/bookings/me",
        params={"user_id": user2_id},
        headers=_auth_header(user1_token),
    )

    assert response.status_code == 200
    assert response.json() == []


def test_booking_history_unauthenticated_returns_401(client):
    response = client.get("/api/bookings/me")
    assert response.status_code == 401


def test_user_with_no_bookings_receives_empty_list(client, user1_auth):
    _, user1_token = user1_auth

    response = client.get("/api/bookings/me", headers=_auth_header(user1_token))

    assert response.status_code == 200
    assert response.json() == []


def test_booking_history_preserves_original_booking_time_total_price(
    client, admin_token, user1_auth
):
    _, user1_token = user1_auth
    event = _create_event(
        client,
        admin_token,
        event_code="PRICE-LOCK",
        ticket_price_paise=25000,
        available_seats=40,
    )
    booking = _book_tickets(client, user1_token, event_id=event["id"], tickets=3)
    assert booking["total_price_paise"] == 75000

    # Admin updates ticket price afterwards; past booking total must remain unchanged.
    update_resp = client.put(
        f"/api/events/{event['id']}",
        json={"ticket_price_paise": 60000},
        headers=_auth_header(admin_token),
    )
    assert update_resp.status_code == 200

    history_resp = client.get("/api/bookings/me", headers=_auth_header(user1_token))
    assert history_resp.status_code == 200
    items = history_resp.json()
    assert len(items) == 1
    assert items[0]["total_price_paise"] == 75000


def test_booking_history_shows_confirmed_and_cancelled_statuses_newest_first(
    client, admin_token, user1_auth, mgmt_env
):
    _, user1_token = user1_auth
    event1 = _create_event(client, admin_token, event_code="ORD-1", available_seats=50)
    event2 = _create_event(client, admin_token, event_code="ORD-2", available_seats=50)

    first = _book_tickets(client, user1_token, event_id=event1["id"], tickets=1)
    second = _book_tickets(client, user1_token, event_id=event2["id"], tickets=2)

    # Set distinct timestamps to test timestamp DESC as well as deterministic ID DESC tie-breaking.
    connection = get_connection(mgmt_env["db_path"])
    try:
        with connection:
            connection.execute(
                "UPDATE bookings SET booked_at = ? WHERE id = ?",
                ("2026-12-01 10:00:00", first["id"]),
            )
            connection.execute(
                "UPDATE bookings SET booked_at = ? WHERE id = ?",
                ("2026-12-02 10:00:00", second["id"]),
            )
    finally:
        connection.close()

    cancel_resp = client.post(
        f"/api/bookings/{first['id']}/cancel",
        headers=_auth_header(user1_token),
    )
    assert cancel_resp.status_code == 200

    history_resp = client.get("/api/bookings/me", headers=_auth_header(user1_token))
    assert history_resp.status_code == 200
    items = history_resp.json()
    assert [item["id"] for item in items] == [second["id"], first["id"]]
    assert [item["status"] for item in items] == ["confirmed", "cancelled"]


def test_booking_history_tie_breaks_same_timestamp_newest_first(
    client, admin_token, user1_auth
):
    _, user1_token = user1_auth
    event = _create_event(client, admin_token, event_code="TIE-1", available_seats=50)

    b1 = _book_tickets(client, user1_token, event_id=event["id"], tickets=1)
    b2 = _book_tickets(client, user1_token, event_id=event["id"], tickets=1)
    b3 = _book_tickets(client, user1_token, event_id=event["id"], tickets=1)

    history_resp = client.get("/api/bookings/me", headers=_auth_header(user1_token))
    assert history_resp.status_code == 200
    assert [item["id"] for item in history_resp.json()] == [b3["id"], b2["id"], b1["id"]]


# --- POST /api/bookings/{booking_id}/cancel ---


def test_user_can_cancel_own_confirmed_booking_and_restores_seats(
    client, admin_token, user1_auth, mgmt_env
):
    user1_id, user1_token = user1_auth
    event = _create_event(client, admin_token, event_code="CAN-001", available_seats=20)
    booking = _book_tickets(client, user1_token, event_id=event["id"], tickets=4)

    assert _get_event_seats(mgmt_env["db_path"], event["id"]) == 16

    cancel_resp = client.post(
        f"/api/bookings/{booking['id']}/cancel",
        headers=_auth_header(user1_token),
    )

    assert cancel_resp.status_code == 200
    data = cancel_resp.json()
    assert data["id"] == booking["id"]
    assert data["user_id"] == user1_id
    assert data["event_id"] == event["id"]
    assert data["tickets"] == 4
    assert data["total_price_paise"] == booking["total_price_paise"]
    assert data["status"] == "cancelled"

    assert _get_booking_status(mgmt_env["db_path"], booking["id"]) == "cancelled"
    assert _get_event_seats(mgmt_env["db_path"], event["id"]) == 20


def test_unauthenticated_user_cannot_cancel_booking(client, admin_token, user1_auth):
    _, user1_token = user1_auth
    event = _create_event(client, admin_token, event_code="CAN-401", available_seats=10)
    booking = _book_tickets(client, user1_token, event_id=event["id"], tickets=2)

    resp = client.post(f"/api/bookings/{booking['id']}/cancel")
    assert resp.status_code == 401


def test_cancel_nonexistent_booking_returns_404(client, user1_auth):
    _, user1_token = user1_auth

    resp = client.post(
        "/api/bookings/999999/cancel",
        headers=_auth_header(user1_token),
    )
    assert resp.status_code == 404


def test_cancel_invalid_booking_id_returns_422(client, user1_auth):
    _, user1_token = user1_auth

    resp = client.post(
        "/api/bookings/not-an-int/cancel",
        headers=_auth_header(user1_token),
    )
    assert resp.status_code == 422


def test_user_cannot_cancel_another_users_booking_returns_403_and_preserves_state(
    client, admin_token, user1_auth, user2_auth, mgmt_env
):
    _, user1_token = user1_auth
    _, user2_token = user2_auth
    event = _create_event(client, admin_token, event_code="CAN-403", available_seats=15)
    booking = _book_tickets(client, user1_token, event_id=event["id"], tickets=3)

    resp = client.post(
        f"/api/bookings/{booking['id']}/cancel",
        headers=_auth_header(user2_token),
    )

    assert resp.status_code == 403
    assert _get_booking_status(mgmt_env["db_path"], booking["id"]) == "confirmed"
    assert _get_event_seats(mgmt_env["db_path"], event["id"]) == 12


def test_repeated_cancellation_returns_409_and_never_restores_seats_twice(
    client, admin_token, user1_auth, mgmt_env
):
    _, user1_token = user1_auth
    event = _create_event(client, admin_token, event_code="CAN-DUP", available_seats=10)
    booking = _book_tickets(client, user1_token, event_id=event["id"], tickets=3)

    first_cancel = client.post(
        f"/api/bookings/{booking['id']}/cancel",
        headers=_auth_header(user1_token),
    )
    assert first_cancel.status_code == 200
    assert _get_event_seats(mgmt_env["db_path"], event["id"]) == 10

    second_cancel = client.post(
        f"/api/bookings/{booking['id']}/cancel",
        headers=_auth_header(user1_token),
    )
    assert second_cancel.status_code == 409
    assert _get_booking_status(mgmt_env["db_path"], booking["id"]) == "cancelled"
    assert _get_event_seats(mgmt_env["db_path"], event["id"]) == 10


def test_cannot_cancel_booking_for_started_event_returns_409_and_preserves_state(
    client, admin_token, user1_auth, mgmt_env
):
    _, user1_token = user1_auth
    event = _create_event(client, admin_token, event_code="CAN-PAST", available_seats=12)
    booking = _book_tickets(client, user1_token, event_id=event["id"], tickets=2)

    # Simulate the event's start time having now passed.
    connection = get_connection(mgmt_env["db_path"])
    try:
        with connection:
            connection.execute(
                "UPDATE events SET event_datetime = ? WHERE id = ?",
                (_past_iso(days=1), event["id"]),
            )
    finally:
        connection.close()

    resp = client.post(
        f"/api/bookings/{booking['id']}/cancel",
        headers=_auth_header(user1_token),
    )

    assert resp.status_code == 409
    assert _get_booking_status(mgmt_env["db_path"], booking["id"]) == "confirmed"
    assert _get_event_seats(mgmt_env["db_path"], event["id"]) == 10


def test_concurrent_cancellations_restore_seats_only_once(
    client, admin_token, user1_auth, mgmt_env
):
    _, user1_token = user1_auth
    event = _create_event(client, admin_token, event_code="CAN-RACE", available_seats=20)
    booking = _book_tickets(client, user1_token, event_id=event["id"], tickets=5)

    assert _get_event_seats(mgmt_env["db_path"], event["id"]) == 15

    barrier = threading.Barrier(2)

    def attempt_cancel() -> int:
        thread_client = TestClient(app)
        barrier.wait()
        resp = thread_client.post(
            f"/api/bookings/{booking['id']}/cancel",
            headers=_auth_header(user1_token),
        )
        return resp.status_code

    with ThreadPoolExecutor(max_workers=2) as executor:
        status_codes = list(executor.map(lambda _: attempt_cancel(), range(2)))

    assert sorted(status_codes) == [200, 409]
    assert _get_booking_status(mgmt_env["db_path"], booking["id"]) == "cancelled"
    assert _get_event_seats(mgmt_env["db_path"], event["id"]) == 20


def test_seat_restoration_failure_rolls_back_booking_status_update(
    client, admin_token, user1_auth, mgmt_env, monkeypatch
):
    user1_id, user1_token = user1_auth
    event = _create_event(client, admin_token, event_code="CAN-RB1", available_seats=10)
    booking = _book_tickets(client, user1_token, event_id=event["id"], tickets=4)

    def fail_restore(*args, **kwargs):
        raise RuntimeError("Simulated seat restoration failure")

    monkeypatch.setattr(booking_repository, "restore_event_seats", fail_restore)

    connection = get_connection(mgmt_env["db_path"])
    try:
        with pytest.raises(RuntimeError, match="Simulated seat restoration failure"):
            cancel_booking(connection, booking_id=booking["id"], user_id=user1_id)
    finally:
        connection.close()

    # Booking status update MUST be rolled back to 'confirmed' and seats stay at 6.
    assert _get_booking_status(mgmt_env["db_path"], booking["id"]) == "confirmed"
    assert _get_event_seats(mgmt_env["db_path"], event["id"]) == 6


def test_cancelled_booking_preserves_history_and_blocks_event_deletion(
    client, admin_token, user1_auth
):
    _, user1_token = user1_auth
    event = _create_event(client, admin_token, event_code="HIST-DEL", available_seats=10)
    booking = _book_tickets(client, user1_token, event_id=event["id"], tickets=2)

    cancel_resp = client.post(
        f"/api/bookings/{booking['id']}/cancel",
        headers=_auth_header(user1_token),
    )
    assert cancel_resp.status_code == 200

    delete_resp = client.delete(
        f"/api/events/{event['id']}",
        headers=_auth_header(admin_token),
    )
    assert delete_resp.status_code == 409

    history_resp = client.get("/api/bookings/me", headers=_auth_header(user1_token))
    assert history_resp.status_code == 200
    items = history_resp.json()
    assert len(items) == 1
    assert items[0]["id"] == booking["id"]
    assert items[0]["status"] == "cancelled"
    assert items[0]["event_code"] == "HIST-DEL"


def test_seat_restoration_sqlite_trigger_failure_rolls_back_status(
    client, admin_token, user1_auth, mgmt_env
):
    _, user1_token = user1_auth
    event = _create_event(client, admin_token, event_code="CAN-TRIG", available_seats=10)
    booking = _book_tickets(client, user1_token, event_id=event["id"], tickets=3)

    connection = get_connection(mgmt_env["db_path"])
    try:
        with connection:
            connection.execute(
                """
                CREATE TRIGGER fail_event_seat_restore
                BEFORE UPDATE ON events
                BEGIN
                    SELECT RAISE(ABORT, 'Simulated seat restore SQL failure');
                END;
                """
            )
    finally:
        connection.close()

    with pytest.raises(sqlite3.DatabaseError):
        client.post(
            f"/api/bookings/{booking['id']}/cancel",
            headers=_auth_header(user1_token),
        )

    assert _get_booking_status(mgmt_env["db_path"], booking["id"]) == "confirmed"
    assert _get_event_seats(mgmt_env["db_path"], event["id"]) == 7


def test_booking_status_update_failure_does_not_restore_seats(
    client, admin_token, user1_auth, mgmt_env, monkeypatch
):
    user1_id, user1_token = user1_auth
    event = _create_event(client, admin_token, event_code="CAN-RB2", available_seats=10)
    booking = _book_tickets(client, user1_token, event_id=event["id"], tickets=4)

    def fail_status_update(*args, **kwargs):
        raise RuntimeError("Simulated booking status update failure")

    monkeypatch.setattr(booking_repository, "cancel_confirmed_booking", fail_status_update)

    connection = get_connection(mgmt_env["db_path"])
    try:
        with pytest.raises(RuntimeError, match="Simulated booking status update failure"):
            cancel_booking(connection, booking_id=booking["id"], user_id=user1_id)
    finally:
        connection.close()

    assert _get_booking_status(mgmt_env["db_path"], booking["id"]) == "confirmed"
    assert _get_event_seats(mgmt_env["db_path"], event["id"]) == 6


def test_cancelled_booking_preserves_history_and_blocks_event_deletion(
    client, admin_token, user1_auth
):
    _, user1_token = user1_auth
    event = _create_event(client, admin_token, event_code="HIST-DEL", available_seats=10)
    booking = _book_tickets(client, user1_token, event_id=event["id"], tickets=2)

    cancel_resp = client.post(
        f"/api/bookings/{booking['id']}/cancel",
        headers=_auth_header(user1_token),
    )
    assert cancel_resp.status_code == 200

    delete_resp = client.delete(
        f"/api/events/{event['id']}",
        headers=_auth_header(admin_token),
    )
    assert delete_resp.status_code == 409

    history_resp = client.get("/api/bookings/me", headers=_auth_header(user1_token))
    assert history_resp.status_code == 200
    items = history_resp.json()
    assert len(items) == 1
    assert items[0]["id"] == booking["id"]
    assert items[0]["status"] == "cancelled"
    assert items[0]["event_code"] == "HIST-DEL"
