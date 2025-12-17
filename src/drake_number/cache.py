import json
import os
import sqlite3
import time
from contextlib import contextmanager
from typing import Any, Dict, Iterable, Optional, Tuple


DEFAULT_TTL_SECONDS = 30 * 24 * 60 * 60  # 30 days


def _db_path() -> str:
    """
    Return the path to the SQLite database file.

    By default this is `drake_cache.sqlite` in the project root, but it can be
    overridden with the DRAKE_CACHE_PATH environment variable.
    """
    return os.getenv("DRAKE_CACHE_PATH", "drake_cache.sqlite")


@contextmanager
def _connect() -> Iterable[sqlite3.Connection]:
    conn = sqlite3.connect(_db_path())
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        yield conn
        conn.commit()
    finally:
        conn.close()


def _ensure_schema() -> None:
    with _connect() as conn:
        cur = conn.cursor()

        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS artist_tracks (
                artist_id TEXT PRIMARY KEY,
                track_ids_json TEXT NOT NULL,
                updated_at REAL NOT NULL
            )
            """
        )

        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS album_tracks (
                album_id TEXT PRIMARY KEY,
                track_ids_json TEXT NOT NULL,
                updated_at REAL NOT NULL
            )
            """
        )

        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS tracks (
                track_id TEXT PRIMARY KEY,
                payload_json TEXT NOT NULL,
                updated_at REAL NOT NULL
            )
            """
        )

        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS artist_search (
                query TEXT PRIMARY KEY,
                payload_json TEXT NOT NULL,
                updated_at REAL NOT NULL
            )
            """
        )

        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS api_search (
                cache_key TEXT PRIMARY KEY,
                payload_json TEXT NOT NULL,
                updated_at REAL NOT NULL
            )
            """
        )

        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS artist_neighbors (
                cache_key TEXT PRIMARY KEY,
                neighbors_json TEXT NOT NULL,
                updated_at REAL NOT NULL
            )
            """
        )


def init_cache() -> None:
    """Initialise the SQLite cache schema."""
    _ensure_schema()


def _is_fresh(updated_at: float, ttl_seconds: float) -> bool:
    return (time.time() - updated_at) < ttl_seconds


def get_artist_tracks(
    artist_id: str,
    ttl_seconds: float = DEFAULT_TTL_SECONDS,
) -> Optional[Tuple[list[str], float]]:
    _ensure_schema()
    with _connect() as conn:
        cur = conn.cursor()
        cur.execute(
            "SELECT track_ids_json, updated_at FROM artist_tracks WHERE artist_id = ?",
            (artist_id,),
        )
        row = cur.fetchone()
        if not row:
            return None
        track_ids_json, updated_at = row
        if not _is_fresh(updated_at, ttl_seconds):
            return None
        return json.loads(track_ids_json), updated_at


def set_artist_tracks(artist_id: str, track_ids: list[str]) -> None:
    _ensure_schema()
    now = time.time()
    with _connect() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO artist_tracks (artist_id, track_ids_json, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(artist_id) DO UPDATE SET
                track_ids_json = excluded.track_ids_json,
                updated_at = excluded.updated_at
            """,
            (artist_id, json.dumps(track_ids), now),
        )


def get_album_tracks(
    album_id: str,
    ttl_seconds: float = DEFAULT_TTL_SECONDS,
) -> Optional[Tuple[list[str], float]]:
    _ensure_schema()
    with _connect() as conn:
        cur = conn.cursor()
        cur.execute(
            "SELECT track_ids_json, updated_at FROM album_tracks WHERE album_id = ?",
            (album_id,),
        )
        row = cur.fetchone()
        if not row:
            return None
        track_ids_json, updated_at = row
        if not _is_fresh(updated_at, ttl_seconds):
            return None
        return json.loads(track_ids_json), updated_at


def set_album_tracks(album_id: str, track_ids: list[str]) -> None:
    _ensure_schema()
    now = time.time()
    with _connect() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO album_tracks (album_id, track_ids_json, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(album_id) DO UPDATE SET
                track_ids_json = excluded.track_ids_json,
                updated_at = excluded.updated_at
            """,
            (album_id, json.dumps(track_ids), now),
        )


def get_track_payload(
    track_id: str,
    ttl_seconds: float = DEFAULT_TTL_SECONDS,
) -> Optional[Dict[str, Any]]:
    _ensure_schema()
    with _connect() as conn:
        cur = conn.cursor()
        cur.execute(
            "SELECT payload_json, updated_at FROM tracks WHERE track_id = ?",
            (track_id,),
        )
        row = cur.fetchone()
        if not row:
            return None
        payload_json, updated_at = row
        if not _is_fresh(updated_at, ttl_seconds):
            return None
        return json.loads(payload_json)


def set_track_payload(track_id: str, payload: Dict[str, Any]) -> None:
    _ensure_schema()
    now = time.time()
    with _connect() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO tracks (track_id, payload_json, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(track_id) DO UPDATE SET
                payload_json = excluded.payload_json,
                updated_at = excluded.updated_at
            """,
            (track_id, json.dumps(payload), now),
        )


def get_artist_search(
    query: str,
    ttl_seconds: float = DEFAULT_TTL_SECONDS,
) -> Optional[list[Dict[str, Any]]]:
    _ensure_schema()
    with _connect() as conn:
        cur = conn.cursor()
        cur.execute(
            "SELECT payload_json, updated_at FROM artist_search WHERE query = ?",
            (query,),
        )
        row = cur.fetchone()
        if not row:
            return None
        payload_json, updated_at = row
        if not _is_fresh(updated_at, ttl_seconds):
            return None
        return json.loads(payload_json)


def set_artist_search(query: str, payload: list[Dict[str, Any]]) -> None:
    _ensure_schema()
    now = time.time()
    with _connect() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO artist_search (query, payload_json, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(query) DO UPDATE SET
                payload_json = excluded.payload_json,
                updated_at = excluded.updated_at
            """,
            (query, json.dumps(payload), now),
        )


# API search cache with query + limit + market key
def get_api_search(
    query: str,
    limit: int,
    market: str,
    ttl_seconds: float = 7 * 24 * 60 * 60,  # 7 days
) -> Optional[list[Dict[str, Any]]]:
    """Get cached API search results with query + limit + market key."""
    _ensure_schema()
    cache_key = f"{query.lower().strip()}|{limit}|{market.upper()}"
    with _connect() as conn:
        cur = conn.cursor()
        # Ensure api_search table exists
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS api_search (
                cache_key TEXT PRIMARY KEY,
                payload_json TEXT NOT NULL,
                updated_at REAL NOT NULL
            )
            """
        )
        cur.execute(
            "SELECT payload_json, updated_at FROM api_search WHERE cache_key = ?",
            (cache_key,),
        )
        row = cur.fetchone()
        if not row:
            return None
        payload_json, updated_at = row
        if not _is_fresh(updated_at, ttl_seconds):
            return None
        return json.loads(payload_json)


def set_api_search(
    query: str,
    limit: int,
    market: str,
    payload: list[Dict[str, Any]],
) -> None:
    """Set cached API search results with query + limit + market key."""
    _ensure_schema()
    cache_key = f"{query.lower().strip()}|{limit}|{market.upper()}"
    now = time.time()
    with _connect() as conn:
        cur = conn.cursor()
        # Ensure table exists
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS api_search (
                cache_key TEXT PRIMARY KEY,
                payload_json TEXT NOT NULL,
                updated_at REAL NOT NULL
            )
            """
        )
        cur.execute(
            """
            INSERT INTO api_search (cache_key, payload_json, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(cache_key) DO UPDATE SET
                payload_json = excluded.payload_json,
                updated_at = excluded.updated_at
            """,
            (cache_key, json.dumps(payload), now),
        )


def get_artist_neighbors_cache(
    artist_id: str,
    include_groups: str,
    max_tracks: int,
    market: str,
    ttl_seconds: float = DEFAULT_TTL_SECONDS,
) -> Optional[Dict[str, Dict[str, Any]]]:
    """
    Get cached artist neighbors map.
    
    Cache key: artist_id|include_groups|max_tracks|market
    Returns: {neighbor_id: {track_id, track_name, cover_url, neighbor_name, neighbor_image}} or None
    """
    _ensure_schema()
    cache_key = f"{artist_id}|{include_groups}|{max_tracks}|{market.upper()}"
    with _connect() as conn:
        cur = conn.cursor()
        cur.execute(
            "SELECT neighbors_json, updated_at FROM artist_neighbors WHERE cache_key = ?",
            (cache_key,),
        )
        row = cur.fetchone()
        if not row:
            return None
        neighbors_json, updated_at = row
        if not _is_fresh(updated_at, ttl_seconds):
            return None
        return json.loads(neighbors_json)


def set_artist_neighbors_cache(
    artist_id: str,
    include_groups: str,
    max_tracks: int,
    market: str,
    neighbors: Dict[str, Dict[str, Any]],
) -> None:
    """
    Cache artist neighbors map.
    
    Cache key: artist_id|include_groups|max_tracks|market
    neighbors: {neighbor_id: {track_id, track_name, cover_url, neighbor_name, neighbor_image}}
    """
    _ensure_schema()
    cache_key = f"{artist_id}|{include_groups}|{max_tracks}|{market.upper()}"
    now = time.time()
    with _connect() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO artist_neighbors (cache_key, neighbors_json, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(cache_key) DO UPDATE SET
                neighbors_json = excluded.neighbors_json,
                updated_at = excluded.updated_at
            """,
            (cache_key, json.dumps(neighbors), now),
        )


