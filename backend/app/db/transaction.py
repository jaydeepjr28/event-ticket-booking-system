from collections.abc import Iterator
from contextlib import contextmanager
import sqlite3


@contextmanager
def immediate_transaction(connection: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """
    Run operations inside an immediate SQLite write transaction.

    Sets a busy timeout before acquiring the write lock with BEGIN IMMEDIATE,
    commits on clean exit, and rolls back if any exception occurs.
    """
    connection.execute("PRAGMA busy_timeout = 30000")
    connection.execute("BEGIN IMMEDIATE")
    try:
        yield connection
        connection.commit()
    except Exception:
        if connection.in_transaction:
            connection.rollback()
        raise
