"""Storage abstraction layer for drake-number.

Defines interfaces for different storage backends and provides implementations.
"""
from abc import ABC, abstractmethod
from typing import Any, Dict, Iterable, List, Optional, Tuple

DEFAULT_TTL_SECONDS = 30 * 24 * 60 * 60  # 30 days
ALGO_VERSION = "1.1"


class ResultStore(ABC):
    """Interface for storing and retrieving compute results."""
    
    @abstractmethod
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
        pass
    
    @abstractmethod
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
        pass


class NeighborStore(ABC):
    """Interface for storing and retrieving artist neighbor data."""

    def iter_neighbor_maps(self) -> Iterable[Tuple[str, Dict[str, Dict[str, Any]]]]:
        """Yield (artist_id, neighbors) for every cached entry, any settings, any age.

        Used to load the cached part of the graph into memory (see graph.py).
        """
        raise NotImplementedError
    
    @abstractmethod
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
        pass
    
    @abstractmethod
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
        pass


class ArtistSearchStore(ABC):
    """Interface for storing and retrieving artist search results."""
    
    @abstractmethod
    def get_api_search(
        self,
        query: str,
        limit: int,
        market: str,
        ttl_seconds: float = 7 * 24 * 60 * 60,  # 7 days
    ) -> Optional[List[Dict[str, Any]]]:
        """Get cached API search results."""
        pass
    
    @abstractmethod
    def set_api_search(
        self,
        query: str,
        limit: int,
        market: str,
        results: List[Dict[str, Any]],
    ) -> None:
        """Cache API search results."""
        pass

