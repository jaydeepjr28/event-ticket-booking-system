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

## Running Tests

```bash
cd backend
pytest -v
```
