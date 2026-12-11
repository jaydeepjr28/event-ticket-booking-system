
import sqlite3
from pathlib import Path


def get_connection(db_path: str | Path) -> sqlite3.Connection:
    """
    Create and return a SQLite database connection.

    Args:
        db_path: Location of the SQLite database file.

    Returns:
        An active SQLite connection.
    """
    db_path = Path(db_path)

    # Ensure the parent directory exists.
    db_path.parent.mkdir(parents=True, exist_ok=True)

    connection = sqlite3.connect(db_path)

    # Allow accessing query results using column names.
    connection.row_factory = sqlite3.Row

    # Enable foreign key constraints.
    connection.execute("PRAGMA foreign_keys = ON")

    return connection
