from datetime import timedelta
import secrets

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
import jwt
import pytest

from app.core.config import get_settings
from app.core.create_admin import main as create_admin_cli
from app.core.security import create_access_token, verify_password
from app.db.connection import get_connection
from app.db.init_db import initialize_database
from app.dependencies.auth import get_current_user, require_admin
from app.main import app
from app.models.user import User
from app.services.auth_service import create_admin_user


@pytest.fixture
def auth_env(tmp_path, monkeypatch):
    """Configure an isolated temporary SQLite database and ephemeral JWT secret."""
    db_path = tmp_path / "auth_test.db"
    jwt_secret = secrets.token_urlsafe(32)

    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("DATABASE_PATH", str(db_path))
    monkeypatch.setenv("JWT_SECRET_KEY", jwt_secret)
    monkeypatch.setenv("JWT_ALGORITHM", "HS256")
    monkeypatch.setenv("JWT_ACCESS_TOKEN_EXPIRE_MINUTES", "60")

    initialize_database(db_path)

    return {
        "db_path": db_path,
        "jwt_secret": jwt_secret,
    }


@pytest.fixture
def client(auth_env):
    """TestClient bound to the FastAPI app using the isolated test database."""
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def protected_client(auth_env):
    """TestClient with routes protected by get_current_user and require_admin."""
    test_app = FastAPI()
    test_app.include_router(app.router)

    @test_app.get("/test/protected")
    def protected_route(current_user: User = Depends(get_current_user)):
        return {
            "id": current_user.id,
            "email": current_user.email,
            "role": current_user.role,
        }

    @test_app.get("/test/admin-only")
    def admin_only_route(admin_user: User = Depends(require_admin)):
        return {
            "id": admin_user.id,
            "email": admin_user.email,
            "role": admin_user.role,
        }

    with TestClient(test_app) as test_client:
        yield test_client


def _register_sample_user(
    client: TestClient,
    *,
    name: str = "Test User",
    email: str = "user@example.com",
    password: str = "StrongPass123",
):
    return client.post(
        "/api/auth/register",
        json={"name": name, "email": email, "password": password},
    )


def test_register_user_success(client):
    response = _register_sample_user(
        client,
        name="Jaydeep Patwa",
        email="jaydeeppatwa123@gmail.com",
        password="password123",
    )

    assert response.status_code == 201
    data = response.json()
    assert isinstance(data["id"], int)
    assert data["name"] == "Jaydeep Patwa"
    assert data["email"] == "jaydeeppatwa123@gmail.com"
    assert data["role"] == "user"
    assert "created_at" in data
    assert "password" not in data
    assert "password_hash" not in data


def test_register_ignores_client_supplied_admin_role(client):
    response = client.post(
        "/api/auth/register",
        json={
            "name": "Regular User",
            "email": "sneaky@example.com",
            "password": "password123",
            "role": "admin",
        },
    )

    assert response.status_code == 201
    assert response.json()["role"] == "user"


def test_register_stores_password_as_secure_hash(client, auth_env):
    plain_password = "MySecretPassword123!"
    response = _register_sample_user(
        client,
        email="hashed@example.com",
        password=plain_password,
    )
    assert response.status_code == 201

    connection = get_connection(auth_env["db_path"])
    try:
        row = connection.execute(
            "SELECT password_hash FROM users WHERE email = ?",
            ("hashed@example.com",),
        ).fetchone()
    finally:
        connection.close()

    assert row is not None
    stored_hash = row["password_hash"]
    assert stored_hash != plain_password
    assert plain_password not in stored_hash
    assert verify_password(plain_password, stored_hash) is True


def test_register_rejects_duplicate_email_with_409(client):
    first = _register_sample_user(client, email="dup@example.com")
    assert first.status_code == 201

    second = _register_sample_user(client, name="Other", email="dup@example.com")
    assert second.status_code == 409
    assert "detail" in second.json()

    # Case-insensitive email uniqueness check
    third = _register_sample_user(client, name="Upper", email="DUP@Example.com")
    assert third.status_code == 409


@pytest.mark.parametrize(
    "invalid_email",
    [
        "not-an-email",
        "missing-domain@",
        "@missing-local.com",
        "spaces in@example.com",
        "",
    ],
)
def test_register_rejects_invalid_email(client, invalid_email):
    response = _register_sample_user(client, email=invalid_email)
    assert response.status_code == 422


@pytest.mark.parametrize(
    "invalid_password",
    [
        "",
        "short",
        "1234567",
        "        ",
    ],
)
def test_register_rejects_invalid_password(client, invalid_password):
    response = _register_sample_user(client, password=invalid_password)
    assert response.status_code == 422


@pytest.mark.parametrize(
    "payload",
    [
        {"email": "noname@example.com", "password": "password123"},
        {"name": "   ", "email": "blank@example.com", "password": "password123"},
        {"name": "No Email", "password": "password123"},
        {"name": "No Password", "email": "nopass@example.com"},
    ],
)
def test_register_rejects_missing_or_blank_required_fields(client, payload):
    response = client.post("/api/auth/register", json=payload)
    assert response.status_code == 422


def test_login_success_and_jwt_contains_expected_claims(client, auth_env):
    reg_response = _register_sample_user(
        client,
        name="Jaydeep Patwa",
        email="jaydeeppatwa123@gmail.com",
        password="password123",
    )
    assert reg_response.status_code == 201
    user_id = reg_response.json()["id"]

    login_response = client.post(
        "/api/auth/login",
        json={
            "email": "jaydeeppatwa123@gmail.com",
            "password": "password123",
        },
    )

    assert login_response.status_code == 200
    body = login_response.json()
    assert body["token_type"] == "bearer"
    assert isinstance(body["access_token"], str)
    assert len(body["access_token"]) > 0

    decoded = jwt.decode(
        body["access_token"],
        auth_env["jwt_secret"],
        algorithms=["HS256"],
    )
    assert decoded["sub"] == str(user_id)
    assert decoded["role"] == "user"
    assert "exp" in decoded
    assert "iat" in decoded
    assert decoded["exp"] > decoded["iat"]


def test_login_rejects_incorrect_password_with_401(client):
    reg_response = _register_sample_user(
        client,
        email="valid@example.com",
        password="correct_password",
    )
    assert reg_response.status_code == 201

    response = client.post(
        "/api/auth/login",
        json={
            "email": "valid@example.com",
            "password": "wrong_password",
        },
    )

    assert response.status_code == 401
    assert "detail" in response.json()


def test_login_rejects_nonexistent_user_with_401(client):
    response = client.post(
        "/api/auth/login",
        json={
            "email": "nobody@example.com",
            "password": "password123",
        },
    )

    assert response.status_code == 401
    assert "detail" in response.json()


def test_valid_jwt_authenticates_user(protected_client):
    reg_response = _register_sample_user(
        protected_client,
        email="authuser@example.com",
        password="password123",
    )
    user_id = reg_response.json()["id"]

    login_response = protected_client.post(
        "/api/auth/login",
        json={"email": "authuser@example.com", "password": "password123"},
    )
    token = login_response.json()["access_token"]

    response = protected_client.get(
        "/test/protected",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 200
    assert response.json() == {
        "id": user_id,
        "email": "authuser@example.com",
        "role": "user",
    }

    me_response = protected_client.get(
        "/api/auth/me",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert me_response.status_code == 200
    me_data = me_response.json()
    assert me_data["id"] == user_id
    assert me_data["email"] == "authuser@example.com"
    assert me_data["role"] == "user"
    assert "password_hash" not in me_data


def test_invalid_jwt_is_rejected_with_401(protected_client, auth_env):
    bad_signature_token = create_access_token(
        user_id=1,
        role="user",
        secret_key="wrong-secret-key-that-does-not-match",
    )

    for bad_header in [
        {"Authorization": "Bearer not.a.valid.jwt"},
        {"Authorization": f"Bearer {bad_signature_token}"},
        {"Authorization": "Basic somebase64token"},
    ]:
        response = protected_client.get("/test/protected", headers=bad_header)
        assert response.status_code == 401


def test_expired_jwt_is_rejected_with_401(protected_client):
    reg_response = _register_sample_user(
        protected_client,
        email="expired@example.com",
        password="password123",
    )
    user_id = reg_response.json()["id"]

    expired_token = create_access_token(
        user_id=user_id,
        role="user",
        expires_delta=timedelta(seconds=-30),
    )

    response = protected_client.get(
        "/test/protected",
        headers={"Authorization": f"Bearer {expired_token}"},
    )
    assert response.status_code == 401


def test_missing_authorization_header_is_rejected_with_401(protected_client):
    response = protected_client.get("/test/protected")
    assert response.status_code == 401


def test_jwt_for_deleted_or_nonexistent_user_is_rejected_with_401(protected_client):
    orphan_token = create_access_token(user_id=999999, role="user")

    response = protected_client.get(
        "/test/protected",
        headers={"Authorization": f"Bearer {orphan_token}"},
    )
    assert response.status_code == 401


def test_admin_authorization_succeeds_for_provisioned_admin(protected_client, auth_env):
    admin_password = secrets.token_urlsafe(16)
    connection = get_connection(auth_env["db_path"])
    try:
        admin_user = create_admin_user(
            connection,
            name="Admin User",
            email="admin@example.com",
            password=admin_password,
        )
    finally:
        connection.close()

    assert admin_user.role == "admin"

    login_response = protected_client.post(
        "/api/auth/login",
        json={"email": "admin@example.com", "password": admin_password},
    )
    assert login_response.status_code == 200
    token = login_response.json()["access_token"]

    decoded = jwt.decode(token, auth_env["jwt_secret"], algorithms=["HS256"])
    assert decoded["role"] == "admin"

    admin_response = protected_client.get(
        "/test/admin-only",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert admin_response.status_code == 200
    assert admin_response.json()["role"] == "admin"


def test_normal_user_denied_admin_authorization_with_403(protected_client):
    _register_sample_user(
        protected_client,
        email="regular@example.com",
        password="password123",
    )

    login_response = protected_client.post(
        "/api/auth/login",
        json={"email": "regular@example.com", "password": "password123"},
    )
    token = login_response.json()["access_token"]

    response = protected_client.get(
        "/test/admin-only",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 403


def test_require_admin_uses_database_role_not_token_claim(protected_client):
    reg_response = _register_sample_user(
        protected_client,
        email="spoof@example.com",
        password="password123",
    )
    user_id = reg_response.json()["id"]

    # Token claims role='admin', while DB record actually has role='user'.
    forged_role_token = create_access_token(user_id=user_id, role="admin")

    response = protected_client.get(
        "/test/admin-only",
        headers={"Authorization": f"Bearer {forged_role_token}"},
    )
    assert response.status_code == 403


def test_production_requires_jwt_secret_key(monkeypatch, tmp_path):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "prod.db"))
    monkeypatch.delenv("JWT_SECRET_KEY", raising=False)

    with pytest.raises(RuntimeError):
        get_settings()


def test_dev_admin_cli_provisions_admin_and_rejects_duplicate(protected_client, auth_env):
    admin_password = secrets.token_urlsafe(16)

    exit_code = create_admin_cli(
        [
            "--name",
            "CLI Admin",
            "--email",
            "cli-admin@example.com",
            "--password",
            admin_password,
        ]
    )
    assert exit_code == 0

    duplicate_exit_code = create_admin_cli(
        [
            "--name",
            "CLI Admin",
            "--email",
            "cli-admin@example.com",
            "--password",
            admin_password,
        ]
    )
    assert duplicate_exit_code == 1

    login_response = protected_client.post(
        "/api/auth/login",
        json={"email": "cli-admin@example.com", "password": admin_password},
    )
    assert login_response.status_code == 200
    token = login_response.json()["access_token"]

    admin_response = protected_client.get(
        "/test/admin-only",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert admin_response.status_code == 200
    assert admin_response.json()["email"] == "cli-admin@example.com"
    assert admin_response.json()["role"] == "admin"
