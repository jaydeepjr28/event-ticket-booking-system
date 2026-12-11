from datetime import datetime, timedelta, timezone
import secrets

from fastapi.testclient import TestClient
import pytest

from app.db.connection import get_connection
from app.db.init_db import initialize_database
from app.main import app
from app.services.auth_service import create_admin_user


@pytest.fixture
def event_env(tmp_path, monkeypatch):
    """Configure an isolated temporary SQLite database and ephemeral JWT secret."""
    db_path = tmp_path / "events_test.db"
    jwt_secret = secrets.token_urlsafe(32)

    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("DATABASE_PATH", str(db_path))
    monkeypatch.setenv("JWT_SECRET_KEY", jwt_secret)
    monkeypatch.setenv("JWT_ALGORITHM", "HS256")
    monkeypatch.setenv("JWT_ACCESS_TOKEN_EXPIRE_MINUTES", "60")

    initialize_database(db_path)

    return {"db_path": db_path, "jwt_secret": jwt_secret}


@pytest.fixture
def client(event_env):
    """TestClient bound to the FastAPI app using the isolated temporary database."""
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def user_token(client):
    """Register and log in a normal user, returning their Bearer token."""
    password = secrets.token_urlsafe(12)
    reg = client.post(
        "/api/auth/register",
        json={
            "name": "Normal User",
            "email": "normal@example.com",
            "password": password,
        },
    )
    assert reg.status_code == 201

    login = client.post(
        "/api/auth/login",
        json={"email": "normal@example.com", "password": password},
    )
    assert login.status_code == 200
    return login.json()["access_token"]


@pytest.fixture
def admin_token(client, event_env):
    """Provision and log in an admin user, returning their Bearer token."""
    password = secrets.token_urlsafe(16)
    connection = get_connection(event_env["db_path"])
    try:
        create_admin_user(
            connection,
            name="Event Admin",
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


def _future_iso(days: int = 10, hours: int = 0) -> str:
    dt = datetime.now(timezone.utc) + timedelta(days=days, hours=hours)
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _past_iso(days: int = 5) -> str:
    dt = datetime.now(timezone.utc) - timedelta(days=days)
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _auth_header(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _sample_event_payload(**overrides) -> dict:
    payload = {
        "event_code": "EVT-101",
        "name": "Tech Summit Nagpur",
        "venue": "Nagpur Convention Center",
        "category": "conference",
        "event_datetime": _future_iso(days=14),
        "ticket_price_paise": 50000,
        "available_seats": 200,
    }
    payload.update(overrides)
    return payload


def _create_event_as_admin(client: TestClient, admin_token: str, **overrides) -> dict:
    response = client.post(
        "/api/events",
        json=_sample_event_payload(**overrides),
        headers=_auth_header(admin_token),
    )
    assert response.status_code == 201
    return response.json()


# --- POST /api/events ---


def test_admin_can_create_event(client, admin_token):
    payload = _sample_event_payload(
        event_code="CONF-2027",
        name="Python Conf",
        venue="Pune Auditorium",
        category="conference",
        ticket_price_paise=149900,
        available_seats=150,
    )

    response = client.post(
        "/api/events",
        json=payload,
        headers=_auth_header(admin_token),
    )

    assert response.status_code == 201
    data = response.json()
    assert isinstance(data["id"], int)
    assert data["event_code"] == "CONF-2027"
    assert data["name"] == "Python Conf"
    assert data["venue"] == "Pune Auditorium"
    assert data["category"] == "conference"
    assert data["event_datetime"] == payload["event_datetime"]
    assert data["ticket_price_paise"] == 149900
    assert isinstance(data["ticket_price_paise"], int)
    assert data["available_seats"] == 150
    assert "created_at" in data


def test_admin_can_create_event_with_past_date_or_zero_price_and_seats(client, admin_token):
    payload = _sample_event_payload(
        event_code="FREE-PAST",
        event_datetime=_past_iso(days=2),
        ticket_price_paise=0,
        available_seats=0,
    )

    response = client.post(
        "/api/events",
        json=payload,
        headers=_auth_header(admin_token),
    )

    assert response.status_code == 201
    data = response.json()
    assert data["ticket_price_paise"] == 0
    assert data["available_seats"] == 0


def test_create_event_normalizes_timezone_datetime_to_utc_iso8601(client, admin_token):
    # 2027-06-15T15:30:00+05:30 == 2027-06-15T10:00:00Z
    response = client.post(
        "/api/events",
        json=_sample_event_payload(
            event_code="TZ-001",
            event_datetime="2027-06-15T15:30:00+05:30",
        ),
        headers=_auth_header(admin_token),
    )

    assert response.status_code == 201
    assert response.json()["event_datetime"] == "2027-06-15T10:00:00Z"


def test_normal_user_cannot_create_event(client, user_token):
    response = client.post(
        "/api/events",
        json=_sample_event_payload(),
        headers=_auth_header(user_token),
    )

    assert response.status_code == 403


def test_unauthenticated_user_cannot_create_event(client):
    response = client.post("/api/events", json=_sample_event_payload())
    assert response.status_code == 401


def test_duplicate_event_code_is_rejected_with_409(client, admin_token):
    _create_event_as_admin(client, admin_token, event_code="DUP-001")

    duplicate_response = client.post(
        "/api/events",
        json=_sample_event_payload(event_code="DUP-001", name="Different Name"),
        headers=_auth_header(admin_token),
    )

    assert duplicate_response.status_code == 409
    assert "detail" in duplicate_response.json()


@pytest.mark.parametrize(
    "overrides",
    [
        {"event_code": ""},
        {"event_code": "   "},
        {"name": ""},
        {"name": "   "},
        {"venue": "   "},
        {"category": ""},
        {"event_datetime": "not-a-valid-datetime"},
        {"event_datetime": "2027-02-30T10:00:00Z"},
        {"ticket_price_paise": -1},
        {"ticket_price_paise": 99.5},
        {"ticket_price_paise": True},
        {"available_seats": -5},
        {"available_seats": 10.5},
        {"available_seats": False},
    ],
)
def test_invalid_event_data_is_rejected_with_422(client, admin_token, overrides):
    response = client.post(
        "/api/events",
        json=_sample_event_payload(**overrides),
        headers=_auth_header(admin_token),
    )

    assert response.status_code == 422


# --- GET /api/events ---


def test_list_upcoming_events_excludes_past_events_and_is_public(client, admin_token):
    past = _create_event_as_admin(
        client,
        admin_token,
        event_code="PAST-01",
        name="Past Concert",
        event_datetime=_past_iso(days=3),
    )
    later = _create_event_as_admin(
        client,
        admin_token,
        event_code="FUT-02",
        name="Later Event",
        event_datetime=_future_iso(days=20),
    )
    sooner = _create_event_as_admin(
        client,
        admin_token,
        event_code="FUT-01",
        name="Sooner Event",
        event_datetime=_future_iso(days=3),
    )

    # Public endpoint: no Authorization header required
    response = client.get("/api/events")

    assert response.status_code == 200
    events = response.json()
    returned_codes = [event["event_code"] for event in events]
    assert past["event_code"] not in returned_codes
    assert returned_codes == [sooner["event_code"], later["event_code"]]


# --- GET /api/events/search ---


def test_search_events_supports_each_filter_individually(client, admin_token):
    _create_event_as_admin(
        client,
        admin_token,
        event_code="SRCH-1",
        name="Rock Music Festival",
        venue="Mumbai Stadium",
        category="concert",
        event_datetime="2027-04-10T18:00:00Z",
        ticket_price_paise=100000,
        available_seats=300,
    )
    _create_event_as_admin(
        client,
        admin_token,
        event_code="SRCH-2",
        name="AI Builders Summit",
        venue="Bengaluru Tech Park",
        category="conference",
        event_datetime="2027-05-20T09:00:00Z",
        ticket_price_paise=25000,
        available_seats=150,
    )
    _create_event_as_admin(
        client,
        admin_token,
        event_code="SRCH-3",
        name="Standup Comedy Night",
        venue="Delhi Club",
        category="comedy",
        event_datetime="2027-06-05T20:00:00Z",
        ticket_price_paise=50000,
        available_seats=80,
    )

    # Partial, case-insensitive name match
    by_name = client.get("/api/events/search", params={"name": "rock music"})
    assert by_name.status_code == 200
    assert [e["event_code"] for e in by_name.json()] == ["SRCH-1"]

    # Partial, case-insensitive venue match
    by_venue = client.get("/api/events/search", params={"venue": "BENGALURU"})
    assert by_venue.status_code == 200
    assert [e["event_code"] for e in by_venue.json()] == ["SRCH-2"]

    # Category match
    by_category = client.get("/api/events/search", params={"category": "COMEDY"})
    assert by_category.status_code == 200
    assert [e["event_code"] for e in by_category.json()] == ["SRCH-3"]

    # Start date filter (date-only includes that full day onward)
    by_start = client.get("/api/events/search", params={"start_date": "2027-05-20"})
    assert by_start.status_code == 200
    assert [e["event_code"] for e in by_start.json()] == ["SRCH-2", "SRCH-3"]

    # End date filter (date-only includes events on that day)
    by_end = client.get("/api/events/search", params={"end_date": "2027-05-20"})
    assert by_end.status_code == 200
    assert [e["event_code"] for e in by_end.json()] == ["SRCH-1", "SRCH-2"]

    # Minimum ticket price
    by_min_price = client.get("/api/events/search", params={"min_price_paise": 50000})
    assert by_min_price.status_code == 200
    assert [e["event_code"] for e in by_min_price.json()] == ["SRCH-1", "SRCH-3"]

    # Maximum ticket price
    by_max_price = client.get("/api/events/search", params={"max_price_paise": 50000})
    assert by_max_price.status_code == 200
    assert [e["event_code"] for e in by_max_price.json()] == ["SRCH-2", "SRCH-3"]


def test_search_events_combines_multiple_filters(client, admin_token):
    _create_event_as_admin(
        client,
        admin_token,
        event_code="MULTI-1",
        name="Indie Music Live",
        venue="Mumbai Hall",
        category="concert",
        event_datetime="2027-07-10T19:00:00Z",
        ticket_price_paise=40000,
    )
    _create_event_as_admin(
        client,
        admin_token,
        event_code="MULTI-2",
        name="Indie Music Gala",
        venue="Mumbai Hall",
        category="concert",
        event_datetime="2027-07-15T19:00:00Z",
        ticket_price_paise=120000,
    )
    _create_event_as_admin(
        client,
        admin_token,
        event_code="MULTI-3",
        name="Indie Music Acoustic",
        venue="Pune Stage",
        category="concert",
        event_datetime="2027-07-12T19:00:00Z",
        ticket_price_paise=35000,
    )

    response = client.get(
        "/api/events/search",
        params={
            "name": "indie",
            "venue": "mumbai",
            "category": "concert",
            "start_date": "2027-07-01",
            "end_date": "2027-07-20",
            "min_price_paise": 30000,
            "max_price_paise": 80000,
        },
    )

    assert response.status_code == 200
    assert [e["event_code"] for e in response.json()] == ["MULTI-1"]


def test_search_events_returns_empty_list_when_no_matches(client, admin_token):
    _create_event_as_admin(client, admin_token, event_code="ONLY-1", name="Jazz Evening")

    response = client.get("/api/events/search", params={"name": "nonexistent-event"})

    assert response.status_code == 200
    assert response.json() == []


def test_search_events_rejects_invalid_date_and_price_ranges(client):
    bad_price_range = client.get(
        "/api/events/search",
        params={"min_price_paise": 50000, "max_price_paise": 10000},
    )
    assert bad_price_range.status_code == 422

    bad_date_range = client.get(
        "/api/events/search",
        params={"start_date": "2027-08-10", "end_date": "2027-08-01"},
    )
    assert bad_date_range.status_code == 422

    bad_date_format = client.get(
        "/api/events/search",
        params={"start_date": "invalid-date"},
    )
    assert bad_date_format.status_code == 422


def test_search_events_handles_sql_like_wildcards_safely(client, admin_token):
    _create_event_as_admin(client, admin_token, event_code="SAFE-1", name="100% Live Show")
    _create_event_as_admin(client, admin_token, event_code="SAFE-2", name="Regular Concert")

    response = client.get("/api/events/search", params={"name": "100%"})
    assert response.status_code == 200
    assert [e["event_code"] for e in response.json()] == ["SAFE-1"]


def test_list_and_search_return_empty_list_when_no_upcoming_events(client, user_token):
    list_response = client.get("/api/events")
    assert list_response.status_code == 200
    assert list_response.json() == []

    search_response = client.get(
        "/api/events/search",
        params={"min_price_paise": 0, "max_price_paise": 0},
        headers=_auth_header(user_token),
    )
    assert search_response.status_code == 200
    assert search_response.json() == []


def test_search_events_supports_iso_datetime_bounds_with_timezones(client, admin_token):
    _create_event_as_admin(
        client,
        admin_token,
        event_code="TIME-1",
        event_datetime="2027-09-01T09:00:00Z",
    )
    _create_event_as_admin(
        client,
        admin_token,
        event_code="TIME-2",
        event_datetime="2027-09-01T15:00:00Z",
    )

    # 2027-09-01T15:30:00+05:30 == 2027-09-01T10:00:00Z -> matches only TIME-2
    response = client.get(
        "/api/events/search",
        params={
            "start_date": "2027-09-01T15:30:00+05:30",
            "end_date": "2027-09-01T18:00:00Z",
        },
    )
    assert response.status_code == 200
    assert [e["event_code"] for e in response.json()] == ["TIME-2"]


# --- PUT /api/events/{event_id} ---


def test_admin_can_update_event_without_overwriting_omitted_fields(client, admin_token):
    created = _create_event_as_admin(
        client,
        admin_token,
        event_code="UPD-001",
        name="Original Title",
        venue="Original Venue",
        category="workshop",
        ticket_price_paise=30000,
        available_seats=75,
    )

    response = client.put(
        f"/api/events/{created['id']}",
        json={
            "name": "Updated Title",
            "ticket_price_paise": 45000,
        },
        headers=_auth_header(admin_token),
    )

    assert response.status_code == 200
    updated = response.json()
    assert updated["id"] == created["id"]
    assert updated["name"] == "Updated Title"
    assert updated["ticket_price_paise"] == 45000
    # Unspecified fields remain preserved
    assert updated["event_code"] == "UPD-001"
    assert updated["venue"] == "Original Venue"
    assert updated["category"] == "workshop"
    assert updated["available_seats"] == 75
    assert updated["event_datetime"] == created["event_datetime"]


def test_admin_can_update_event_keeping_same_event_code(client, admin_token):
    created = _create_event_as_admin(client, admin_token, event_code="SAME-01")

    response = client.put(
        f"/api/events/{created['id']}",
        json=_sample_event_payload(event_code="SAME-01", name="Renamed Event"),
        headers=_auth_header(admin_token),
    )

    assert response.status_code == 200
    assert response.json()["name"] == "Renamed Event"


def test_normal_user_and_unauthenticated_cannot_update_event(client, admin_token, user_token):
    created = _create_event_as_admin(client, admin_token, event_code="AUTH-UPD")

    user_resp = client.put(
        f"/api/events/{created['id']}",
        json={"name": "Hijacked"},
        headers=_auth_header(user_token),
    )
    assert user_resp.status_code == 403

    anon_resp = client.put(
        f"/api/events/{created['id']}",
        json={"name": "Hijacked"},
    )
    assert anon_resp.status_code == 401


def test_update_to_duplicate_event_code_is_rejected_with_409(client, admin_token):
    _create_event_as_admin(client, admin_token, event_code="CODE-A")
    second = _create_event_as_admin(client, admin_token, event_code="CODE-B")

    response = client.put(
        f"/api/events/{second['id']}",
        json={"event_code": "CODE-A"},
        headers=_auth_header(admin_token),
    )

    assert response.status_code == 409


def test_update_nonexistent_event_returns_404(client, admin_token):
    response = client.put(
        "/api/events/999999",
        json={"name": "Ghost Event"},
        headers=_auth_header(admin_token),
    )

    assert response.status_code == 404


def test_update_rejects_empty_payload_or_null_required_field(client, admin_token):
    created = _create_event_as_admin(client, admin_token, event_code="VAL-UPD")

    empty_resp = client.put(
        f"/api/events/{created['id']}",
        json={},
        headers=_auth_header(admin_token),
    )
    assert empty_resp.status_code == 422

    null_resp = client.put(
        f"/api/events/{created['id']}",
        json={"name": None},
        headers=_auth_header(admin_token),
    )
    assert null_resp.status_code == 422


# --- DELETE /api/events/{event_id} ---


def test_admin_can_delete_event_without_bookings(client, admin_token):
    created = _create_event_as_admin(client, admin_token, event_code="DEL-001")

    delete_response = client.delete(
        f"/api/events/{created['id']}",
        headers=_auth_header(admin_token),
    )
    assert delete_response.status_code == 200

    list_response = client.get("/api/events")
    assert all(e["id"] != created["id"] for e in list_response.json())


def test_normal_user_and_unauthenticated_cannot_delete_event(client, admin_token, user_token):
    created = _create_event_as_admin(client, admin_token, event_code="DEL-AUTH")

    user_resp = client.delete(
        f"/api/events/{created['id']}",
        headers=_auth_header(user_token),
    )
    assert user_resp.status_code == 403

    anon_resp = client.delete(f"/api/events/{created['id']}")
    assert anon_resp.status_code == 401


def test_delete_nonexistent_event_returns_404(client, admin_token):
    response = client.delete(
        "/api/events/999999",
        headers=_auth_header(admin_token),
    )
    assert response.status_code == 404


def test_delete_event_with_existing_bookings_returns_409_and_preserves_bookings(
    client, admin_token, event_env
):
    created = _create_event_as_admin(client, admin_token, event_code="BOOKED-01")

    # Insert a user and booking row directly in SQLite to simulate existing booking history.
    connection = get_connection(event_env["db_path"])
    try:
        with connection:
            user_cursor = connection.execute(
                """
                INSERT INTO users (name, email, password_hash, role)
                VALUES (?, ?, ?, ?)
                """,
                ("Booker", "booker@example.com", "placeholder_hash", "user"),
            )
            connection.execute(
                """
                INSERT INTO bookings (user_id, event_id, tickets, total_price_paise, status)
                VALUES (?, ?, ?, ?, ?)
                """,
                (user_cursor.lastrowid, created["id"], 2, 100000, "confirmed"),
            )
    finally:
        connection.close()

    delete_response = client.delete(
        f"/api/events/{created['id']}",
        headers=_auth_header(admin_token),
    )
    assert delete_response.status_code == 409
    assert "detail" in delete_response.json()

    # Verify both the event and its booking history are still intact.
    connection = get_connection(event_env["db_path"])
    try:
        event_count = connection.execute(
            "SELECT COUNT(*) FROM events WHERE id = ?",
            (created["id"],),
        ).fetchone()[0]
        booking_count = connection.execute(
            "SELECT COUNT(*) FROM bookings WHERE event_id = ?",
            (created["id"],),
        ).fetchone()[0]
    finally:
        connection.close()

    assert event_count == 1
    assert booking_count == 1
