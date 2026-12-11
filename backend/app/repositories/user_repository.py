import sqlite3

from app.models.user import User

USER_COLUMNS = "id, name, email, password_hash, role, created_at"


class DuplicateEmailError(Exception):
    """Raised when attempting to insert a user with an already-registered email."""


def create_user(
    connection: sqlite3.Connection,
    *,
    name: str,
    email: str,
    password_hash: str,
    role: str = "user",
) -> User:
    """Insert a new user record into SQLite and return the created User."""
    normalized_email = email.strip().lower()
    try:
        with connection:
            cursor = connection.execute(
                """
                INSERT INTO users (name, email, password_hash, role)
                VALUES (?, ?, ?, ?)
                """,
                (name.strip(), normalized_email, password_hash, role),
            )
    except sqlite3.IntegrityError as exc:
        if "users.email" in str(exc) or "UNIQUE constraint failed" in str(exc):
            raise DuplicateEmailError(f"Email already registered: {normalized_email}") from exc
        raise

    created_user = get_user_by_id(connection, cursor.lastrowid)
    if created_user is None:
        raise RuntimeError("Newly created user record could not be loaded")
    return created_user


def get_user_by_email(connection: sqlite3.Connection, email: str) -> User | None:
    """Fetch a user by email address, or return None if not found."""
    normalized_email = email.strip().lower()
    row = connection.execute(
        f"SELECT {USER_COLUMNS} FROM users WHERE email = ?",
        (normalized_email,),
    ).fetchone()
    return User.from_row(row) if row is not None else None


def get_user_by_id(connection: sqlite3.Connection, user_id: int) -> User | None:
    """Fetch a user by primary key ID, or return None if not found."""
    row = connection.execute(
        f"SELECT {USER_COLUMNS} FROM users WHERE id = ?",
        (user_id,),
    ).fetchone()
    return User.from_row(row) if row is not None else None
