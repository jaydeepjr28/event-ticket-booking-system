import sqlite3

from app.core.security import create_access_token, hash_password, verify_password
from app.models.user import User
from app.repositories.user_repository import (
    DuplicateEmailError,
    create_user,
    get_user_by_email,
)
from app.schemas.auth import LoginRequest, RegisterRequest, TokenResponse


class EmailAlreadyExistsError(Exception):
    """Raised when registration attempts to reuse an existing email address."""


class InvalidCredentialsError(Exception):
    """Raised when login credentials do not match any user account."""


def _create_account(
    connection: sqlite3.Connection,
    *,
    name: str,
    email: str,
    password: str,
    role: str,
) -> User:
    if get_user_by_email(connection, email) is not None:
        raise EmailAlreadyExistsError("An account with this email already exists")

    password_hash = hash_password(password)
    try:
        return create_user(
            connection,
            name=name,
            email=email,
            password_hash=password_hash,
            role=role,
        )
    except DuplicateEmailError as exc:
        raise EmailAlreadyExistsError("An account with this email already exists") from exc


def register_user(connection: sqlite3.Connection, payload: RegisterRequest) -> User:
    """Register a standard user account, always assigning the 'user' role."""
    return _create_account(
        connection,
        name=payload.name,
        email=str(payload.email),
        password=payload.password,
        role="user",
    )


def create_admin_user(
    connection: sqlite3.Connection,
    *,
    name: str,
    email: str,
    password: str,
) -> User:
    """Provision an admin user account using validated fields and secure password hashing."""
    validated = RegisterRequest(name=name, email=email, password=password)
    return _create_account(
        connection,
        name=validated.name,
        email=str(validated.email),
        password=validated.password,
        role="admin",
    )


def authenticate_user(connection: sqlite3.Connection, payload: LoginRequest) -> User:
    """Verify user credentials against SQLite and return the authenticated User."""
    user = get_user_by_email(connection, str(payload.email))
    if user is None or not verify_password(payload.password, user.password_hash):
        raise InvalidCredentialsError("Invalid email or password")
    return user


def login_user(connection: sqlite3.Connection, payload: LoginRequest) -> TokenResponse:
    """Authenticate credentials and issue a signed JWT access token."""
    user = authenticate_user(connection, payload)
    access_token = create_access_token(user_id=user.id, role=user.role)
    return TokenResponse(access_token=access_token, token_type="bearer")
