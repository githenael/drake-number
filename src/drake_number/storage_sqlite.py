"""SQLite implementations of storage interfaces."""
import hashlib
import json
import sqlite3
import time
from contextlib import contextmanager
from typing import Any, Dict, Iterable, List, Optional

from .storage import (
    ArtistSearchStore,
    NeighborStore,
    ResultStore,
    ALGO_VERSION,
    DEFAULT_TTL_SECONDS,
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
    """Create a hash of compute settings for cache key."""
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


class SQLiteResultStore(ResultStore):
    """SQLite implementation of ResultStore."""
    
    def __init__(self, db_path: str, ensure_schema_fn):
        self.db_path = db_path
        self._ensure_schema = ensure_schema_fn
    
    @contextmanager
    def _connect(self) -> Iterable[sqlite3.Connection]:
        """Create a SQLite connection with WAL mode and busy timeout."""
        conn = sqlite3.connect(self.db_path)
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA busy_timeout=5000")
            conn.execute("PRAGMA foreign_keys=ON")
            yield conn
            conn.commit()
        finally:
            conn.close()
    
    def _is_fresh(self, updated_at: float, ttl_seconds: float) -> bool:
        """Check if cache entry is still fresh."""
        return time.time() - updated_at < ttl_seconds
    
    def get_compute_result(
        self,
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
        """Get cached compute result."""
        self._ensure_schema()
        settings_hash = _compute_settings_hash(
            mode, max_depth, max_nodes, max_tracks, include_groups, market, refine
        )
        cache_key = f"{source_id}|{target_id}|{settings_hash}|{algo_version}"
        
        with self._connect() as conn:
            cur = conn.cursor()
            cur.execute(
                "SELECT result_json, updated_at FROM compute_results WHERE cache_key = ?",
                (cache_key,),
            )
            row = cur.fetchone()
            if not row:
                return None
            result_json, updated_at = row
            if not self._is_fresh(updated_at, ttl_seconds):
                return None
            return json.loads(result_json)
    
    def set_compute_result(
        self,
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
        """Cache compute result."""
        if self._ensure_schema:
            self._ensure_schema()
        settings_hash = _compute_settings_hash(
            mode, max_depth, max_nodes, max_tracks, include_groups, market, refine
        )
        cache_key = f"{source_id}|{target_id}|{settings_hash}|{algo_version}"
        now = time.time()
        
        with self._connect() as conn:
            cur = conn.cursor()
            # Create table if it doesn't exist
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS compute_results (
                    cache_key TEXT PRIMARY KEY,
                    result_json TEXT NOT NULL,
                    updated_at REAL NOT NULL
                )
                """
            )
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


class SQLiteNeighborStore(NeighborStore):
    """SQLite implementation of NeighborStore."""

    def iter_neighbor_maps(self):
        with self._connect() as conn:
            exists = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='artist_neighbors'"
            ).fetchone()
            if not exists:
                return
            for cache_key, neighbors_json in conn.execute(
                "SELECT cache_key, neighbors_json FROM artist_neighbors"
            ):
                yield cache_key.split("|", 1)[0], json.loads(neighbors_json)
    
    def __init__(self, db_path: str, ensure_schema_fn):
        self.db_path = db_path
        self._ensure_schema = ensure_schema_fn
    
    @contextmanager
    def _connect(self) -> Iterable[sqlite3.Connection]:
        """Create a SQLite connection with WAL mode and busy timeout."""
        conn = sqlite3.connect(self.db_path)
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA busy_timeout=5000")
            conn.execute("PRAGMA foreign_keys=ON")
            yield conn
            conn.commit()
        finally:
            conn.close()
    
    def _is_fresh(self, updated_at: float, ttl_seconds: float) -> bool:
        """Check if cache entry is still fresh."""
        return time.time() - updated_at < ttl_seconds
    
    def get_artist_neighbors(
        self,
        artist_id: str,
        include_groups: str,
        max_tracks: int,
        market: str,
        algo_version: str = ALGO_VERSION,
        ttl_seconds: float = DEFAULT_TTL_SECONDS,
    ) -> Optional[Dict[str, Dict[str, Any]]]:
        """Get cached artist neighbors."""
        if self._ensure_schema:
            self._ensure_schema()
        cache_key = f"{artist_id}|{include_groups}|{max_tracks}|{market.upper()}|{algo_version}"
        
        with self._connect() as conn:
            cur = conn.cursor()
            # Create table if it doesn't exist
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
                "SELECT neighbors_json, updated_at FROM artist_neighbors WHERE cache_key = ?",
                (cache_key,),
            )
            row = cur.fetchone()
            if not row:
                return None
            neighbors_json, updated_at = row
            if not self._is_fresh(updated_at, ttl_seconds):
                return None
            return json.loads(neighbors_json)
    
    def set_artist_neighbors(
        self,
        artist_id: str,
        include_groups: str,
        max_tracks: int,
        market: str,
        neighbors: Dict[str, Dict[str, Any]],
        algo_version: str = ALGO_VERSION,
    ) -> None:
        """Cache artist neighbors."""
        if self._ensure_schema:
            self._ensure_schema()
        cache_key = f"{artist_id}|{include_groups}|{max_tracks}|{market.upper()}|{algo_version}"
        now = time.time()
        
        with self._connect() as conn:
            cur = conn.cursor()
            # Create table if it doesn't exist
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
                INSERT INTO artist_neighbors (cache_key, neighbors_json, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(cache_key) DO UPDATE SET
                    neighbors_json = excluded.neighbors_json,
                    updated_at = excluded.updated_at
                """,
                (cache_key, json.dumps(neighbors), now),
            )


class SQLiteArtistSearchStore(ArtistSearchStore):
    """SQLite implementation of ArtistSearchStore."""
    
    def __init__(self, db_path: str, ensure_schema_fn):
        self.db_path = db_path
        self._ensure_schema = ensure_schema_fn
    
    @contextmanager
    def _connect(self) -> Iterable[sqlite3.Connection]:
        """Create a SQLite connection with WAL mode and busy timeout."""
        conn = sqlite3.connect(self.db_path)
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA busy_timeout=5000")
            conn.execute("PRAGMA foreign_keys=ON")
            yield conn
            conn.commit()
        finally:
            conn.close()
    
    def _is_fresh(self, updated_at: float, ttl_seconds: float) -> bool:
        """Check if cache entry is still fresh."""
        return time.time() - updated_at < ttl_seconds
    
    def get_api_search(
        self,
        query: str,
        limit: int,
        market: str,
        ttl_seconds: float = 7 * 24 * 60 * 60,
    ) -> Optional[List[Dict[str, Any]]]:
        """Get cached API search results."""
        if self._ensure_schema:
            self._ensure_schema()
        cache_key = f"{query.lower().strip()}|{limit}|{market.upper()}"
        
        with self._connect() as conn:
            cur = conn.cursor()
            # Create table if it doesn't exist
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
            if not self._is_fresh(updated_at, ttl_seconds):
                return None
            return json.loads(payload_json)
    
    def set_api_search(
        self,
        query: str,
        limit: int,
        market: str,
        results: List[Dict[str, Any]],
    ) -> None:
        """Cache API search results."""
        if self._ensure_schema:
            self._ensure_schema()
        cache_key = f"{query.lower().strip()}|{limit}|{market.upper()}"
        now = time.time()
        
        with self._connect() as conn:
            cur = conn.cursor()
            # Create table if it doesn't exist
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
                (cache_key, json.dumps(results), now),
            )

