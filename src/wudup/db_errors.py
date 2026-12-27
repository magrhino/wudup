"""Database errors shared by the schema, backup, and CRUD modules."""

from __future__ import annotations


class DatabaseError(RuntimeError):
    """Raised when the SQLite schema cannot be initialized safely."""


class DatabaseUpgradeError(DatabaseError):
    """The database was left unchanged; the message says what to do next."""
