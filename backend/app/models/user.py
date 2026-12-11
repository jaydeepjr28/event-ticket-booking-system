from dataclasses import dataclass
import sqlite3


@dataclass(frozen=True, slots=True)
class User:
    """Domain representation of a row in the users table."""

    id: int
    name: str
    email: str
    password_hash: str
    role: str
    created_at: str

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> "User":
        """Map a SQLite row to a User instance."""
        return cls(
            id=row["id"],
            name=row["name"],
            email=row["email"],
            password_hash=row["password_hash"],
            role=row["role"],
            created_at=row["created_at"],
        )
