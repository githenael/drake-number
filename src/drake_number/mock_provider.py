"""Sample artists and songs, for tests and trying the app offline.

Returns deterministic data from a fixture JSON file.
"""
import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

# Path to fixture JSON file
# Try multiple possible locations
POSSIBLE_PATHS = [
    Path(__file__).parent.parent.parent / "tests" / "fixtures" / "mock_data.json",
    Path(__file__).parent.parent / "tests" / "fixtures" / "mock_data.json",
    Path(__file__).parent / "fixtures" / "mock_data.json",
]

_fixture_data: Optional[Dict[str, Any]] = None


def _load_fixture() -> Dict[str, Any]:
    """Load fixture data from JSON file."""
    global _fixture_data
    if _fixture_data is not None:
        return _fixture_data
    
    # Try each possible path
    fixture_path = None
    for path in POSSIBLE_PATHS:
        if path.exists():
            fixture_path = path
            break
    
    if fixture_path is None:
        # Also try relative to current working directory
        cwd_path = Path.cwd() / "tests" / "fixtures" / "mock_data.json"
        if cwd_path.exists():
            fixture_path = cwd_path
        else:
            paths_str = ", ".join(str(p) for p in POSSIBLE_PATHS)
            raise FileNotFoundError(
                f"Mock fixture file not found in any of these locations: {paths_str}, {cwd_path}. "
                "Please ensure tests/fixtures/mock_data.json exists."
            )
    
    with open(fixture_path, "r", encoding="utf-8") as f:
        _fixture_data = json.load(f)
    
    return _fixture_data


def search_artist(
    name: str,
    limit: int = 5,
    *,
    refresh_cache: bool = False,
) -> List[Dict[str, Any]]:
    """
    Search for artists by name (mock implementation).
    
    Returns a list of dicts with keys: id, name, popularity.
    """
    fixture = _load_fixture()
    artists = fixture.get("artists", [])
    
    # Simple case-insensitive substring matching
    query_lower = name.lower()
    matches = []
    
    for artist in artists:
        artist_name = artist.get("name", "").lower()
        if query_lower in artist_name or artist_name in query_lower:
            matches.append({
                "id": artist.get("id"),
                "name": artist.get("name"),
                "popularity": artist.get("popularity", 0),
            })
    
    # Sort by exact match first, then by popularity
    exact_matches = [a for a in matches if a["name"].lower() == query_lower]
    other_matches = [a for a in matches if a not in exact_matches]
    
    exact_matches.sort(key=lambda x: x["popularity"], reverse=True)
    other_matches.sort(key=lambda x: x["popularity"], reverse=True)
    
    result = exact_matches + other_matches
    return result[:limit]


def get_artist(artist_id: str) -> Dict[str, Any]:
    """
    Fetch artist info by ID (mock implementation).
    
    Returns a dict with keys: id, name, image_url.
    """
    fixture = _load_fixture()
    artists = fixture.get("artists", [])
    
    for artist in artists:
        if artist.get("id") == artist_id:
            return {
                "id": artist.get("id"),
                "name": artist.get("name"),
                "image_url": artist.get("image_url"),
            }
    
    # Artist not found - return minimal dict
    return {
        "id": artist_id,
        "name": artist_id,
        "image_url": None,
    }


def get_artist_neighbors(
    artist_id: str,
    max_tracks: int = 100,
    include_groups: str = "album,single,appears_on,compilation",
    market: str = "US",
    refresh_cache: bool = False,
) -> Dict[str, Dict[str, Any]]:
    """
    Get neighbors for an artist (mock implementation).
    
    Returns a dict: {neighbor_artist_id: {track_id, track_name, cover_url, neighbor_name, neighbor_image}}
    """
    fixture = _load_fixture()
    neighbors_data = fixture.get("neighbors", {})
    
    artist_neighbors = dict(neighbors_data.get(artist_id, {}))
    if os.getenv("MOCK_HIDDEN_LINKS") == "1":
        # Songs "Spotify" has but the game's cache doesn't, for testing live checks.
        artist_neighbors.update(fixture.get("hidden_neighbors", {}).get(artist_id, {}))
    result: Dict[str, Dict[str, Any]] = {}
    
    for neighbor_id, neighbor_info in artist_neighbors.items():
        track_id = neighbor_info.get("track_id")
        track_name = neighbor_info.get("track_name")
        cover_url = neighbor_info.get("cover_url")
        neighbor_name = neighbor_info.get("neighbor_name", neighbor_id)
        
        # Get neighbor image from artist data
        neighbor_artist = get_artist(neighbor_id)
        neighbor_image = neighbor_artist.get("image_url")
        
        result[neighbor_id] = {
            "track_id": track_id,
            "track_name": track_name,
            "cover_url": cover_url,
            "neighbor_name": neighbor_name,
            "neighbor_image": neighbor_image,
        }
    
    return result


def get_tracks_batch(track_ids: List[str]) -> List[Dict[str, Any]]:
    """
    Fetch tracks in batch (mock implementation).
    
    Returns tracks in the same order as input track_ids.
    Each track has the simplified structure:
    {
        "track_id": str,
        "track_name": str,
        "artists": [{"id": str, "name": str}, ...],
        "album_cover_url": str | None,
    }
    """
    fixture = _load_fixture()
    tracks_data = fixture.get("tracks", {})
    
    result = []
    for track_id in track_ids:
        track = tracks_data.get(track_id)
        if track:
            result.append({
                "track_id": track.get("track_id", track_id),
                "track_name": track.get("track_name", ""),
                "artists": track.get("artists", []),
                "album_cover_url": track.get("album_cover_url"),
            })
        else:
            # Track not found - return minimal structure
            result.append({
                "track_id": track_id,
                "track_name": "",
                "artists": [],
                "album_cover_url": None,
            })
    
    return result

