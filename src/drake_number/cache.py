import hashlib
import json
import os
import sqlite3
import threading
import time
from contextlib import contextmanager
from typing import Any, Dict, Iterable, Optional, Tuple


DEFAULT_TTL_SECONDS = 30 * 24 * 60 * 60  # 30 days
# Which songs an artist has, and the routes built from them. Short, so new releases show up.
SONGS_TTL_SECONDS = 7 * 24 * 60 * 60
ALGO_VERSION = "1.3"  # Increment when algorithm changes to invalidate cache (1.1: filter compilations >10 artists, prefer direct collaborations; 1.2: stricter validation to ensure source artist is actually on track; 1.3: wider passes no longer reuse the first pass's short song list)

# Thread-safe schema initialization flag
_schema_initialized = False
_schema_lock = threading.Lock()


def _db_path() -> str:
    """
    Return the path to the SQLite database file.

    Same order as Config: CACHE_DB_URL, then SQLITE_PATH, then DRAKE_CACHE_PATH,
    then `drake_cache.sqlite` in the working directory. (This used to read only
    DRAKE_CACHE_PATH, so a SQLITE_PATH on a mounted volume was silently ignored.)
    """
    return (
        os.getenv("CACHE_DB_URL")
        or os.getenv("SQLITE_PATH")
        or os.getenv("DRAKE_CACHE_PATH")
        or "drake_cache.sqlite"
    )


@contextmanager
def _connect() -> Iterable[sqlite3.Connection]:
    """
    Create a SQLite connection with WAL mode and busy timeout for better concurrency.
    
    Uses Write-Ahead Logging (WAL) mode for concurrent reads/writes and sets
    busy_timeout to 5000ms to handle concurrent access gracefully.
    """
    conn = sqlite3.connect(_db_path())
    try:
        # Enable WAL mode for better concurrency (allows simultaneous reads and writes)
        conn.execute("PRAGMA journal_mode=WAL")
        # Set busy timeout to 5000ms (wait up to 5 seconds if database is locked)
        conn.execute("PRAGMA busy_timeout=5000")
        # Enable foreign key constraints
        conn.execute("PRAGMA foreign_keys=ON")
        yield conn
        conn.commit()
    finally:
        conn.close()


def _ensure_schema() -> None:
    """
    Ensure database schema is initialized (thread-safe, idempotent).
    
    Uses a lock to prevent multiple threads from initializing simultaneously,
    and a flag to skip redundant initialization.
    """
    global _schema_initialized
    
    # Fast path: schema already initialized
    if _schema_initialized:
        return
    
    # Double-checked locking pattern for thread safety
    with _schema_lock:
        if _schema_initialized:
            return
        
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

            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS compute_results (
                    cache_key TEXT PRIMARY KEY,
                    result_json TEXT NOT NULL,
                    updated_at REAL NOT NULL
                )
                """
            )
        
        _schema_initialized = True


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
    """
    Cache a single track payload.
    
    Uses a short transaction (auto-committed on context exit).
    """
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


def set_track_payloads_batch(track_payloads: Dict[str, Dict[str, Any]]) -> None:
    """
    Cache multiple track payloads in a single transaction for better performance.
    
    Args:
        track_payloads: Dict mapping track_id -> payload dict
    """
    if not track_payloads:
        return
    
    _ensure_schema()
    now = time.time()
    # Batch insert in a single transaction
    with _connect() as conn:
        cur = conn.cursor()
        for track_id, payload in track_payloads.items():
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
        # Transaction commits automatically on context exit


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
    _ensure_schema()  # Schema check is now cached, so this is fast
    cache_key = f"{query.lower().strip()}|{limit}|{market.upper()}"
    with _connect() as conn:
        cur = conn.cursor()
        # No need to CREATE TABLE here - _ensure_schema already did it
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
    _ensure_schema()  # Schema check is now cached, so this is fast
    cache_key = f"{query.lower().strip()}|{limit}|{market.upper()}"
    now = time.time()
    with _connect() as conn:
        cur = conn.cursor()
        # No need to CREATE TABLE here - _ensure_schema already did it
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
    algo_version: str = ALGO_VERSION,
    ttl_seconds: float = DEFAULT_TTL_SECONDS,
) -> Optional[Dict[str, Dict[str, Any]]]:
    """
    Get cached artist neighbors map.
    
    Cache key: artist_id|include_groups|max_tracks|market|algo_version
    Returns: {neighbor_id: {track_id, track_name, cover_url, neighbor_name, neighbor_image}} or None
    """
    _ensure_schema()
    cache_key = f"{artist_id}|{include_groups}|{max_tracks}|{market.upper()}|{algo_version}"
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
    algo_version: str = ALGO_VERSION,
) -> None:
    """
    Cache artist neighbors map.
    
    Cache key: artist_id|include_groups|max_tracks|market|algo_version
    neighbors: {neighbor_id: {track_id, track_name, cover_url, neighbor_name, neighbor_image}}
    """
    _ensure_schema()
    cache_key = f"{artist_id}|{include_groups}|{max_tracks}|{market.upper()}|{algo_version}"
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


def _compute_settings_hash(
    mode: str,
    max_depth: int,
    max_nodes: int,
    max_tracks: Optional[int],
    include_groups: Optional[str],
    market: str,
    refine: bool,
) -> str:
    """
    Create a hash of compute settings for cache key.
    
    Args:
        mode: "fast" or "widen"
        max_depth: Maximum BFS depth
        max_nodes: Maximum nodes to expand
        max_tracks: Max tracks (fast mode only, None for widen)
        include_groups: Include groups (fast mode only, None for widen)
        market: Market code
        refine: Whether refinement was applied
    
    Returns:
        SHA256 hash of settings (first 16 chars for readability)
    """
    settings = {
        "mode": mode,
        "max_depth": max_depth,
        "max_nodes": max_nodes,
        "max_tracks": max_tracks,
        "include_groups": include_groups,
        "market": market.upper(),
        "refine": refine,
    }
    settings_str = json.dumps(settings, sort_keys=True)
    return hashlib.sha256(settings_str.encode()).hexdigest()[:16]


def get_compute_result_cache(
    source_id: str,
    target_id: str,
    mode: str,
    max_depth: int,
    max_nodes: int,
    max_tracks: Optional[int],
    include_groups: Optional[str],
    market: str,
    refine: bool,
    algo_version: str = ALGO_VERSION,
    ttl_seconds: float = DEFAULT_TTL_SECONDS,
) -> Optional[Dict[str, Any]]:
    """
    Get cached compute result.
    
    Cache key: source_id|target_id|settings_hash|algo_version
    Returns: Complete compute result JSON or None
    """
    _ensure_schema()
    settings_hash = _compute_settings_hash(
        mode, max_depth, max_nodes, max_tracks, include_groups, market, refine
    )
    cache_key = f"{source_id}|{target_id}|{settings_hash}|{algo_version}"
    
    with _connect() as conn:
        cur = conn.cursor()
        cur.execute(
            "SELECT result_json, updated_at FROM compute_results WHERE cache_key = ?",
            (cache_key,),
        )
        row = cur.fetchone()
        if not row:
            return None
        result_json, updated_at = row
        if not _is_fresh(updated_at, ttl_seconds):
            return None
        return json.loads(result_json)


def set_compute_result_cache(
    source_id: str,
    target_id: str,
    mode: str,
    max_depth: int,
    max_nodes: int,
    max_tracks: Optional[int],
    include_groups: Optional[str],
    market: str,
    refine: bool,
    result: Dict[str, Any],
    algo_version: str = ALGO_VERSION,
) -> None:
    """
    Cache compute result.
    
    Cache key: source_id|target_id|settings_hash|algo_version
    result: Complete compute result JSON
    """
    _ensure_schema()
    settings_hash = _compute_settings_hash(
        mode, max_depth, max_nodes, max_tracks, include_groups, market, refine
    )
    cache_key = f"{source_id}|{target_id}|{settings_hash}|{algo_version}"
    now = time.time()
    
    with _connect() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO compute_results (cache_key, result_json, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(cache_key) DO UPDATE SET
                result_json = excluded.result_json,
                updated_at = excluded.updated_at
            """,
            (cache_key, json.dumps(result), now),
        )


def cleanup_expired_cache(ttl_seconds: float = DEFAULT_TTL_SECONDS) -> Dict[str, int]:
    """
    Clean up expired cache entries from all tables.
    
    Returns:
        Dict with counts of deleted entries per table
    """
    _ensure_schema()
    now = time.time()
    cutoff = now - ttl_seconds
    
    deleted_counts = {}
    
    with _connect() as conn:
        cur = conn.cursor()
        
        # Clean up each table
        tables = [
            "artist_tracks",
            "album_tracks",
            "tracks",
            "artist_search",
            "api_search",
            "artist_neighbors",
            "compute_results",
        ]
        
        for table in tables:
            cur.execute(f"DELETE FROM {table} WHERE updated_at < ?", (cutoff,))
            deleted_counts[table] = cur.rowcount
    
    return deleted_counts


