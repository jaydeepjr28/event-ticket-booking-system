import argparse
import getpass
import os
import sys

from pydantic import ValidationError

from app.core.config import get_settings
from app.db.connection import get_connection
from app.db.init_db import initialize_database
from app.services.auth_service import EmailAlreadyExistsError, create_admin_user


def provision_admin(*, name: str, email: str, password: str) -> int:
    """Create a development admin user in the configured SQLite database."""
    settings = get_settings()
    initialize_database(settings.database_path)

    connection = get_connection(settings.database_path)
    try:
        admin = create_admin_user(
            connection,
            name=name,
            email=email,
            password=password,
        )
    except (EmailAlreadyExistsError, ValidationError) as exc:
        print(f"Error provisioning admin user: {exc}", file=sys.stderr)
        return 1
    finally:
        connection.close()

    print(f"Admin account created: id={admin.id}, email={admin.email}, role={admin.role}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Provision a development admin user without hardcoding credentials.",
    )
    parser.add_argument(
        "--name",
        default=os.getenv("ADMIN_NAME", ""),
        help="Admin full name (or set ADMIN_NAME env var).",
    )
    parser.add_argument(
        "--email",
        default=os.getenv("ADMIN_EMAIL", ""),
        help="Admin email address (or set ADMIN_EMAIL env var).",
    )
    parser.add_argument(
        "--password",
        default=os.getenv("ADMIN_PASSWORD", ""),
        help="Admin password; if omitted, prompts interactively.",
    )
    args = parser.parse_args(argv)

    name = args.name.strip() or input("Admin name: ").strip()
    email = args.email.strip() or input("Admin email: ").strip()
    password = args.password or getpass.getpass("Admin password (min 8 chars): ")

    return provision_admin(name=name, email=email, password=password)


if __name__ == "__main__":
    raise SystemExit(main())
