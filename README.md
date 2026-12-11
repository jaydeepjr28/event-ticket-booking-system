# Event Ticket Booking System

FastAPI + raw SQLite (`sqlite3`) backend for the Event Ticket Booking System.

## Backend Setup

```bash
cd backend
python -m venv myenv
# Windows PowerShell:
.\myenv\Scripts\Activate.ps1
pip install -r requirements.txt
```

Copy `backend/.env.example` to `backend/.env` and set a strong `JWT_SECRET_KEY` (required when `APP_ENV=production`):

```bash
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

## Running the API

```bash
cd backend
uvicorn app.main:app --reload
```

## Provisioning a Development Admin Account

Public registration (`POST /api/auth/register`) always assigns the `user` role. To provision an admin account safely in development without hardcoding passwords:

```bash
cd backend
python -m app.core.create_admin --name "Admin User" --email "admin@example.com"
```

You will be prompted interactively for the password (or you may pass `ADMIN_NAME`, `ADMIN_EMAIL`, and `ADMIN_PASSWORD` via environment variables).

## Event Management APIs

All ticket prices (`ticket_price_paise`) are stored and returned as non-negative integer paise (no floating-point currency). Event timestamps (`event_datetime`) are validated as ISO 8601 and stored in canonical UTC format (`YYYY-MM-DDTHH:MM:SSZ`).

### 1. Create Event (Admin Only)

`POST /api/events` (requires `Authorization: Bearer <admin-token>`)

Request:
```json
{
  "event_code": "CONF-2027",
  "name": "Python Conf",
  "venue": "Pune Auditorium",
  "category": "conference",
  "event_datetime": "2027-06-15T10:00:00Z",
  "ticket_price_paise": 149900,
  "available_seats": 150
}
```

Response (`201 Created`):
```json
{
  "id": 1,
  "event_code": "CONF-2027",
  "name": "Python Conf",
  "venue": "Pune Auditorium",
  "category": "conference",
  "event_datetime": "2027-06-15T10:00:00Z",
  "ticket_price_paise": 149900,
  "available_seats": 150,
  "created_at": "2026-12-11 07:20:00"
}
```

Errors: `401` unauthenticated, `403` non-admin user, `409` duplicate `event_code`, `422` validation failure.

### 2. List Upcoming Events (Public)

`GET /api/events`

Returns events whose `event_datetime` has not yet passed (in UTC), ordered chronologically. Returns `[]` when no upcoming events exist.

Response (`200 OK`):
```json
[
  {
    "id": 1,
    "event_code": "CONF-2027",
    "name": "Python Conf",
    "venue": "Pune Auditorium",
    "category": "conference",
    "event_datetime": "2027-06-15T10:00:00Z",
    "ticket_price_paise": 149900,
    "available_seats": 150,
    "created_at": "2026-12-11 07:20:00"
  }
]
```

### 3. Search & Filter Events (Public)

`GET /api/events/search`

Optional query parameters (combinable):
- `name`: partial, case-insensitive substring match against event name
- `venue`: partial, case-insensitive substring match against venue
- `category`: partial, case-insensitive substring match against category
- `start_date`: inclusive start bound (`YYYY-MM-DD` expands to `00:00:00Z`, or full ISO 8601 datetime)
- `end_date`: inclusive end bound (`YYYY-MM-DD` expands to `23:59:59Z`, or full ISO 8601 datetime)
- `min_price_paise`: minimum integer price in paise (`>= 0`)
- `max_price_paise`: maximum integer price in paise (`>= 0`)

Example request:
```http
GET /api/events/search?name=python&venue=pune&min_price_paise=50000&max_price_paise=200000&start_date=2027-06-01&end_date=2027-06-30
```

Response (`200 OK`): array of matching event objects (or `[]` if none match). Returns `422` for invalid date formats or inverted date/price ranges.

### 4. Update Event (Admin Only)

`PUT /api/events/{event_id}` (requires `Authorization: Bearer <admin-token>`)

Supports partial or full field updates; omitted fields retain their existing values, and explicit `null` values or empty payloads (`{}`) are rejected with `422`.

Request:
```json
{
  "name": "Python Conf India",
  "ticket_price_paise": 175000
}
```

Response (`200 OK`):
```json
{
  "id": 1,
  "event_code": "CONF-2027",
  "name": "Python Conf India",
  "venue": "Pune Auditorium",
  "category": "conference",
  "event_datetime": "2027-06-15T10:00:00Z",
  "ticket_price_paise": 175000,
  "available_seats": 150,
  "created_at": "2026-12-11 07:20:00"
}
```

Errors: `401` unauthenticated, `403` non-admin user, `404` event not found, `409` conflicting `event_code`, `422` invalid data.

### 5. Delete Event (Admin Only)

`DELETE /api/events/{event_id}` (requires `Authorization: Bearer <admin-token>`)

Response (`200 OK`):
```json
{
  "message": "Event deleted successfully",
  "id": 1
}
```

Errors: `401` unauthenticated, `403` non-admin user, `404` event not found, `409` when existing bookings reference the event (booking history is preserved).

### 6. Add Seats to an Event (Admin Only)

`POST /api/events/{event_id}/add-seats` (requires `Authorization: Bearer <admin-token>`)

Request:
```json
{
  "seats": 50
}
```

Response (`200 OK`):
```json
{
  "id": 1,
  "event_code": "CONF-2027",
  "name": "Python Conf India",
  "venue": "Pune Auditorium",
  "category": "conference",
  "event_datetime": "2027-06-15T10:00:00Z",
  "ticket_price_paise": 175000,
  "available_seats": 200,
  "created_at": "2026-12-11 07:20:00"
}
```

Errors: `401` unauthenticated, `403` non-admin user, `404` event not found, `422` invalid seat quantity (must be a whole integer `>= 1`).

## Ticket Booking API

### Book Tickets (Authenticated User)

`POST /api/events/{event_id}/book` (requires `Authorization: Bearer <user-token>`)

Reserves seats atomically using SQLite `BEGIN IMMEDIATE` transactions so concurrent requests cannot oversell remaining seats. The authenticated user is resolved strictly from the Bearer JWT, and `total_price_paise` is computed using integer arithmetic (`ticket_price_paise * tickets`).

Request:
```json
{
  "tickets": 2
}
```

Response (`201 Created`):
```json
{
  "id": 1,
  "user_id": 2,
  "event_id": 1,
  "tickets": 2,
  "total_price_paise": 350000,
  "booked_at": "2026-12-11 10:55:00",
  "status": "confirmed"
}
```

Errors:
- `401 Unauthorized`: missing or invalid Bearer JWT
- `404 Not Found`: event does not exist
- `409 Conflict`: insufficient available seats or event has already started
- `422 Unprocessable Entity`: `tickets` is not a whole integer `>= 1`

### Get My Bookings (Authenticated User)

`GET /api/bookings/me` (requires `Authorization: Bearer <user-token>`)

Returns the authenticated user's bookings (both `confirmed` and `cancelled`) joined with event details, ordered newest first (`booked_at DESC, id DESC`). Original booking-time `total_price_paise` is preserved even if the event's ticket price changes later. Returns `[]` if the user has no bookings.

Response (`200 OK`):
```json
[
  {
    "id": 1,
    "event_id": 1,
    "event_name": "Python Conf India",
    "event_code": "CONF-2027",
    "venue": "Pune Auditorium",
    "event_datetime": "2027-06-15T10:00:00Z",
    "tickets": 2,
    "total_price_paise": 350000,
    "booked_at": "2026-12-11 10:55:00",
    "status": "confirmed"
  }
]
```

Errors:
- `401 Unauthorized`: missing or invalid Bearer JWT

### Cancel Booking (Authenticated Owner)

`POST /api/bookings/{booking_id}/cancel` (requires `Authorization: Bearer <user-token>`)

Atomically transitions a `confirmed` booking owned by the authenticated user to `cancelled` and restores its booked `tickets` back to the event's `available_seats` inside a single SQLite `BEGIN IMMEDIATE` transaction. Concurrent or repeated cancellation attempts cannot restore seats more than once.

Response (`200 OK`):
```json
{
  "id": 1,
  "user_id": 2,
  "event_id": 1,
  "tickets": 2,
  "total_price_paise": 350000,
  "booked_at": "2026-12-11 10:55:00",
  "status": "cancelled"
}
```

Errors:
- `401 Unauthorized`: missing or invalid Bearer JWT
- `403 Forbidden`: booking belongs to another user
- `404 Not Found`: booking does not exist
- `409 Conflict`: booking is already cancelled or the event has already started
- `422 Unprocessable Entity`: invalid `booking_id` path parameter

## Running Tests

```bash
cd backend
pytest -v
```
