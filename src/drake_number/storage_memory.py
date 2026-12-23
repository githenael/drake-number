"""In-memory fake storage implementations for testing."""
import hashlib
import json
import time
from typing import Any, Dict, List, Optional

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


class MemoryResultStore(ResultStore):
    """In-memory implementation of ResultStore for testing."""
    
    def __init__(self):
        self._data: Dict[str, tuple[Dict[str, Any], float]] = {}
    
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
        settings_hash = _compute_settings_hash(
            mode, max_depth, max_nodes, max_tracks, include_groups, market, refine
        )
        cache_key = f"{source_id}|{target_id}|{settings_hash}|{algo_version}"
        
        if cache_key not in self._data:
            return None
        
        result, updated_at = self._data[cache_key]
        if time.time() - updated_at > ttl_seconds:
            del self._data[cache_key]
            return None
        
        return result
    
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
        settings_hash = _compute_settings_hash(
            mode, max_depth, max_nodes, max_tracks, include_groups, market, refine
        )
        cache_key = f"{source_id}|{target_id}|{settings_hash}|{algo_version}"
        self._data[cache_key] = (result, time.time())


class MemoryNeighborStore(NeighborStore):
    """In-memory implementation of NeighborStore for testing."""
    
    def __init__(self):
        self._data: Dict[str, tuple[Dict[str, Dict[str, Any]], float]] = {}

    def iter_neighbor_maps(self):
        for cache_key, (neighbors, _updated) in list(self._data.items()):
            yield cache_key.split("|", 1)[0], neighbors
    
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
        cache_key = f"{artist_id}|{include_groups}|{max_tracks}|{market.upper()}|{algo_version}"
        
        if cache_key not in self._data:
            return None
        
        neighbors, updated_at = self._data[cache_key]
        if time.time() - updated_at > ttl_seconds:
            del self._data[cache_key]
            return None
        
        return neighbors
    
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
        cache_key = f"{artist_id}|{include_groups}|{max_tracks}|{market.upper()}|{algo_version}"
        self._data[cache_key] = (neighbors, time.time())


class MemoryArtistSearchStore(ArtistSearchStore):
    """In-memory implementation of ArtistSearchStore for testing."""
    
    def __init__(self):
        self._data: Dict[str, tuple[List[Dict[str, Any]], float]] = {}
    
    def get_api_search(
        self,
        query: str,
        limit: int,
        market: str,
        ttl_seconds: float = 7 * 24 * 60 * 60,
    ) -> Optional[List[Dict[str, Any]]]:
        """Get cached API search results."""
        cache_key = f"{query.lower().strip()}|{limit}|{market.upper()}"
        
        if cache_key not in self._data:
            return None
        
        results, updated_at = self._data[cache_key]
        if time.time() - updated_at > ttl_seconds:
            del self._data[cache_key]
            return None
        
        return results
    
    def set_api_search(
        self,
        query: str,
        limit: int,
        market: str,
        results: List[Dict[str, Any]],
    ) -> None:
        """Cache API search results."""
        cache_key = f"{query.lower().strip()}|{limit}|{market.upper()}"
        self._data[cache_key] = (results, time.time())

