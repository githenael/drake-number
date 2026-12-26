"""The SQLite file where the site keeps what searches find."""
import os
import sqlite3
from contextlib import contextmanager
from typing import Iterator


def path() -> str:
    """CACHE_DB_URL, then SQLITE_PATH, then DRAKE_CACHE_PATH, then a file in the working directory."""
    return (
        os.getenv("CACHE_DB_URL")
        or os.getenv("SQLITE_PATH")
        or os.getenv("DRAKE_CACHE_PATH")
        or "drake_cache.sqlite"
    )


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    """A connection that commits at the end. Readers and one writer can work at the same time (WAL)."""
    conn = sqlite3.connect(path())
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=5000")  # wait for a writer to finish instead of failing
        yield conn
        conn.commit()
    finally:
        conn.close()
