"""Factory for creating storage instances."""
import os
from typing import Optional

from .storage import ArtistSearchStore, NeighborStore, ResultStore
from .storage_memory import (
    MemoryArtistSearchStore,
    MemoryNeighborStore,
    MemoryResultStore,
)
from .storage_sqlite import (
    SQLiteArtistSearchStore,
    SQLiteNeighborStore,
    SQLiteResultStore,
)

# Global storage instances
_result_store: Optional[ResultStore] = None
_neighbor_store: Optional[NeighborStore] = None
_artist_search_store: Optional[ArtistSearchStore] = None


def init_storage(use_memory: bool = False) -> None:
    """Initialize storage instances.
    
    Args:
        use_memory: If True, use in-memory stores (for testing). Otherwise use SQLite.
    """
    global _result_store, _neighbor_store, _artist_search_store
    
    if use_memory:
        _result_store = MemoryResultStore()
        _neighbor_store = MemoryNeighborStore()
        _artist_search_store = MemoryArtistSearchStore()
    else:
        # Import here to avoid circular dependencies
        from .cache import _db_path, _ensure_schema
        
        db_path = _db_path()
        _result_store = SQLiteResultStore(db_path, _ensure_schema)
        _neighbor_store = SQLiteNeighborStore(db_path, _ensure_schema)
        _artist_search_store = SQLiteArtistSearchStore(db_path, _ensure_schema)


def get_result_store() -> ResultStore:
    """Get the result store instance."""
    if _result_store is None:
        init_storage()
    assert _result_store is not None
    return _result_store


def get_neighbor_store() -> NeighborStore:
    """Get the neighbor store instance."""
    if _neighbor_store is None:
        init_storage()
    assert _neighbor_store is not None
    return _neighbor_store


def get_artist_search_store() -> ArtistSearchStore:
    """Get the artist search store instance."""
    if _artist_search_store is None:
        init_storage()
    assert _artist_search_store is not None
    return _artist_search_store

