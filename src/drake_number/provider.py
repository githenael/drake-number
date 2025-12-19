"""Provider abstraction layer for Spotify and mock data sources."""
from typing import TYPE_CHECKING, Any, Dict, List

if TYPE_CHECKING:
    from .config import Config

# Global provider functions (initialized at startup)
_search_artist_fn = None
_get_artist_fn = None
_get_artist_neighbors_fn = None
_get_tracks_batch_fn = None


def init_provider(config: "Config") -> None:
    """Initialize provider functions based on configuration."""
    global _search_artist_fn, _get_artist_fn, _get_artist_neighbors_fn, _get_tracks_batch_fn
    
    if config.provider == "mock":
        from . import mock_provider
        _search_artist_fn = mock_provider.search_artist
        _get_artist_fn = mock_provider.get_artist
        _get_artist_neighbors_fn = mock_provider.get_artist_neighbors
        _get_tracks_batch_fn = mock_provider.get_tracks_batch
    else:  # spotify
        from . import spotify_client
        _search_artist_fn = spotify_client.search_artist
        _get_artist_fn = spotify_client.get_artist
        _get_artist_neighbors_fn = spotify_client.get_artist_neighbors
        _get_tracks_batch_fn = spotify_client.get_tracks_batch


def search_artist(name: str, limit: int = 5, *, refresh_cache: bool = False) -> List[Dict[str, Any]]:
    """Search for artists by name."""
    if _search_artist_fn is None:
        raise RuntimeError("Provider not initialized. Call init_provider() first.")
    return _search_artist_fn(name, limit, refresh_cache=refresh_cache)


def get_artist(artist_id: str) -> Dict[str, Any]:
    """Fetch artist info by ID."""
    if _get_artist_fn is None:
        raise RuntimeError("Provider not initialized. Call init_provider() first.")
    return _get_artist_fn(artist_id)


def get_artist_neighbors(
    artist_id: str,
    max_tracks: int = 100,
    include_groups: str = "album,single,appears_on,compilation",
    market: str = "US",
    refresh_cache: bool = False,
) -> Dict[str, Dict[str, Any]]:
    """Get neighbors for an artist."""
    if _get_artist_neighbors_fn is None:
        raise RuntimeError("Provider not initialized. Call init_provider() first.")
    return _get_artist_neighbors_fn(artist_id, max_tracks, include_groups, market, refresh_cache)


def get_tracks_batch(track_ids: List[str]) -> List[Dict[str, Any]]:
    """Fetch tracks in batch."""
    if _get_tracks_batch_fn is None:
        raise RuntimeError("Provider not initialized. Call init_provider() first.")
    return _get_tracks_batch_fn(track_ids)


