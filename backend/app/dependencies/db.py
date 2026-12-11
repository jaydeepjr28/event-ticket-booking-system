from collections.abc import Iterator
from pathlib import Path
import sqlite3

from fastapi import Depends

from app.core.config import get_settings
from app.db.connection import get_connection


def get_db_path() -> Path:
    """Resolve the active SQLite database path from runtime configuration."""
    return get_settings().database_path


def get_db(db_path: Path = Depends(get_db_path)) -> Iterator[sqlite3.Connection]:
    """Yield a per-request SQLite connection and ensure it closes cleanly."""
    connection = get_connection(db_path)
    try:
        yield connection
    finally:
        connection.close()
