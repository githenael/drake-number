import os
import time
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

import requests

from . import cache


SPOTIFY_TOKEN_URL = "https://accounts.spotify.com/api/token"
SPOTIFY_SEARCH_URL = "https://api.spotify.com/v1/search"
SPOTIFY_ARTISTS_URL = "https://api.spotify.com/v1/artists"
SPOTIFY_ALBUMS_URL = "https://api.spotify.com/v1/albums"
SPOTIFY_TRACKS_URL = "https://api.spotify.com/v1/tracks"


@dataclass
class _TokenCache:
    access_token: Optional[str] = None
    expires_at: float = 0.0  # unix timestamp

    def is_valid(self) -> bool:
        # Add small safety margin so we refresh slightly before expiry
        return bool(self.access_token) and time.time() < self.expires_at - 5


_token_cache = _TokenCache()


class SpotifyAuthError(RuntimeError):
    """Raised when Spotify authentication fails."""


class SpotifyAPIError(RuntimeError):
    """Raised when Spotify Web API returns an error response."""


def _get_client_credentials() -> tuple[str, str]:
    client_id = os.getenv("SPOTIFY_CLIENT_ID")
    client_secret = os.getenv("SPOTIFY_CLIENT_SECRET")

    if not client_id or not client_secret:
        raise SpotifyAuthError(
            "Missing SPOTIFY_CLIENT_ID or SPOTIFY_CLIENT_SECRET in environment."
        )

    return client_id, client_secret


def get_access_token() -> str:
    """
    Obtain an app-only access token using the Client Credentials flow.

    The token is cached in-memory along with its expiry time to avoid
    unnecessary calls to Spotify's auth endpoint.
    """
    if _token_cache.is_valid():
        return _token_cache.access_token  # type: ignore[return-value]

    client_id, client_secret = _get_client_credentials()

    try:
        response = requests.post(
            SPOTIFY_TOKEN_URL,
            data={"grant_type": "client_credentials"},
            auth=(client_id, client_secret),
            timeout=10,
        )
    except requests.RequestException as exc:
        raise SpotifyAuthError(f"Failed to request access token: {exc}") from exc

    if response.status_code != 200:
        raise SpotifyAuthError(
            f"Spotify token endpoint returned {response.status_code}: {response.text}"
        )

    data = response.json()
    access_token = data.get("access_token")
    expires_in = data.get("expires_in", 0)

    if not access_token:
        raise SpotifyAuthError("Spotify token response missing access_token.")

    _token_cache.access_token = access_token
    _token_cache.expires_at = time.time() + float(expires_in or 0)

    return access_token


def _auth_headers() -> Dict[str, str]:
    token = get_access_token()
    return {"Authorization": f"Bearer {token}"}


def search_artist(
    name: str,
    limit: int = 5,
    *,
    refresh_cache: bool = False,
) -> List[Dict[str, Any]]:
    """
    Search for artists by name.

    Returns a list of dicts with keys: id, name, popularity.
    Raises SpotifyAPIError on non-200 responses.
    """
    # Cache by raw query string; small result set and stable enough.
    if not refresh_cache:
        cached = cache.get_artist_search(name)
        if cached is not None:
            return cached

    params = {
        "q": name,
        "type": "artist",
        "limit": limit,
    }

    try:
        response = requests.get(
            SPOTIFY_SEARCH_URL,
            headers=_auth_headers(),
            params=params,
            timeout=10,
        )
    except requests.RequestException as exc:
        raise SpotifyAPIError(f"Failed to call Spotify search API: {exc}") from exc

    if response.status_code != 200:
        raise SpotifyAPIError(
            f"Spotify search endpoint returned {response.status_code}: {response.text}"
        )

    data = response.json()
    items = (
        data.get("artists", {}).get("items", [])
        if isinstance(data, dict)
        else []
    )

    results: List[Dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        results.append(
            {
                "id": item.get("id"),
                "name": item.get("name"),
                "popularity": item.get("popularity"),
            }
        )

    cache.set_artist_search(name, results)
    return results


def get_artist_top_track_ids(artist_id: str, market: str = "US") -> List[str]:
    """
    Return the IDs of an artist's top tracks in a given market.
    """
    url = f"{SPOTIFY_ARTISTS_URL}/{artist_id}/top-tracks"
    params = {"market": market}

    try:
        response = requests.get(
            url,
            headers=_auth_headers(),
            params=params,
            timeout=10,
        )
    except requests.RequestException as exc:
        raise SpotifyAPIError(f"Failed to call Spotify top-tracks API: {exc}") from exc

    if response.status_code != 200:
        raise SpotifyAPIError(
            f"Spotify top-tracks endpoint returned {response.status_code}: {response.text}"
        )

    data = response.json()
    tracks = data.get("tracks", []) if isinstance(data, dict) else []
    return [t.get("id") for t in tracks if isinstance(t, dict) and t.get("id")]


def get_artist_album_ids(
    artist_id: str,
    include_groups: str = "album,single,appears_on",
    market: str = "US",
) -> List[str]:
    """
    Return all album IDs for an artist for the given market.

    Follows Spotify pagination until there are no more pages.
    """
    album_ids: List[str] = []
    url = f"{SPOTIFY_ARTISTS_URL}/{artist_id}/albums"
    params: Dict[str, Any] = {
        "include_groups": include_groups,
        "market": market,
        "limit": 50,
        "offset": 0,
    }

    while True:
        try:
            response = requests.get(
                url,
                headers=_auth_headers(),
                params=params,
                timeout=10,
            )
        except requests.RequestException as exc:
            raise SpotifyAPIError(
                f"Failed to call Spotify artist-albums API: {exc}"
            ) from exc

        if response.status_code != 200:
            raise SpotifyAPIError(
                f"Spotify artist-albums endpoint returned {response.status_code}: {response.text}"
            )

        data = response.json()
        items = data.get("items", []) if isinstance(data, dict) else []

        for item in items:
            if isinstance(item, dict) and item.get("id"):
                album_ids.append(item["id"])

        # Prepare for next page
        if not isinstance(data, dict) or not data.get("next"):
            break

        params["offset"] = params.get("offset", 0) + params.get("limit", 50)

    return album_ids


def get_album_track_ids(album_id: str, market: str = "US") -> List[str]:
    """
    Return all track IDs for an album, following pagination.
    """
    track_ids: List[str] = []
    url = f"{SPOTIFY_ALBUMS_URL}/{album_id}/tracks"
    params: Dict[str, Any] = {
        "limit": 50,
        "offset": 0,
        "market": market,
    }

    # Check cache first
    cached = cache.get_album_tracks(album_id)
    if cached is not None:
        track_ids_json, _updated_at = cached
        return track_ids_json

    while True:
        try:
            response = requests.get(
                url,
                headers=_auth_headers(),
                params=params,
                timeout=10,
            )
        except requests.RequestException as exc:
            raise SpotifyAPIError(
                f"Failed to call Spotify album-tracks API: {exc}"
            ) from exc

        if response.status_code != 200:
            raise SpotifyAPIError(
                f"Spotify album-tracks endpoint returned {response.status_code}: {response.text}"
            )

        data = response.json()
        items = data.get("items", []) if isinstance(data, dict) else []

        for item in items:
            if isinstance(item, dict) and item.get("id"):
                track_ids.append(item["id"])

        # Prepare for next page
        if not isinstance(data, dict) or not data.get("next"):
            break

        params["offset"] = params.get("offset", 0) + params.get("limit", 50)

    cache.set_album_tracks(album_id, track_ids)
    return track_ids


def get_artist_track_ids(
    artist_id: str,
    max_tracks: int = 100,
    market: str = "US",
) -> List[str]:
    """
    Combine top tracks and album tracks for an artist, dedupe, and clamp
    the result to at most `max_tracks` IDs.
    """
    # Check cache first (note: cache stores full track ID list; we trim locally).
    cached = cache.get_artist_tracks(artist_id)
    if cached is not None:
        track_ids, _updated_at = cached
        # Respect max_tracks bound
        return track_ids[:max_tracks]

    seen: set[str] = set()
    result: List[str] = []

    # 1. Top tracks
    for tid in get_artist_top_track_ids(artist_id, market=market):
        if tid not in seen:
            seen.add(tid)
            result.append(tid)
            if len(result) >= max_tracks:
                cache.set_artist_tracks(artist_id, result)
                return result

    # 2. Album tracks (paginate albums + album tracks until we hit max_tracks)
    album_ids = get_artist_album_ids(artist_id, market=market)
    for album_id in album_ids:
        for tid in get_album_track_ids(album_id, market=market):
            if tid not in seen:
                seen.add(tid)
                result.append(tid)
                if len(result) >= max_tracks:
                    cache.set_artist_tracks(artist_id, result)
                    return result

    cache.set_artist_tracks(artist_id, result)
    return result


def get_tracks(track_ids: List[str]) -> List[Dict[str, Any]]:
    """
    Fetch full track objects for a list of track IDs.

    The Spotify API allows up to 50 IDs per request.
    """
    if not track_ids:
        return []

    tracks: List[Dict[str, Any]] = []
    url = f"{SPOTIFY_ALBUMS_URL}/../tracks"  # resolves to /v1/tracks

    # Chunk into batches of 50
    for i in range(0, len(track_ids), 50):
        batch = track_ids[i : i + 50]
        params = {"ids": ",".join(batch)}

        try:
            response = requests.get(
                url,
                headers=_auth_headers(),
                params=params,
                timeout=10,
            )
        except requests.RequestException as exc:
            raise SpotifyAPIError(
                f"Failed to call Spotify tracks API: {exc}"
            ) from exc

        if response.status_code != 200:
            raise SpotifyAPIError(
                f"Spotify tracks endpoint returned {response.status_code}: {response.text}"
            )

        data = response.json()
        batch_tracks = data.get("tracks", []) if isinstance(data, dict) else []
        for t in batch_tracks:
            if isinstance(t, dict):
                tracks.append(t)

    return tracks


def get_artist(artist_id: str) -> Dict[str, Any]:
    """
    Fetch artist info by ID.

    Returns a dict with keys: id, name.
    """
    url = f"{SPOTIFY_ARTISTS_URL}/{artist_id}"

    try:
        response = requests.get(
            url,
            headers=_auth_headers(),
            timeout=10,
        )
    except requests.RequestException as exc:
        raise SpotifyAPIError(f"Failed to call Spotify artist API: {exc}") from exc

    if response.status_code != 200:
        raise SpotifyAPIError(
            f"Spotify artist endpoint returned {response.status_code}: {response.text}"
        )

    data = response.json()
    return {
        "id": data.get("id"),
        "name": data.get("name"),
    }


def get_track(track_id: str) -> Dict[str, Any]:
    """
    Fetch a single track and return a simplified structure:

    {
        "track_id": str,
        "track_name": str,
        "artists": [{"id": str, "name": str}, ...],
    }
    """
    # Check cache first
    cached = cache.get_track_payload(track_id)
    if cached is not None:
        return cached

    url = f"{SPOTIFY_TRACKS_URL}/{track_id}"

    try:
        response = requests.get(
            url,
            headers=_auth_headers(),
            timeout=10,
        )
    except requests.RequestException as exc:
        raise SpotifyAPIError(f"Failed to call Spotify track API: {exc}") from exc

    if response.status_code != 200:
        raise SpotifyAPIError(
            f"Spotify track endpoint returned {response.status_code}: {response.text}"
        )

    data = response.json()
    artists_data = data.get("artists", []) if isinstance(data, dict) else []
    artists: List[Dict[str, Any]] = []
    for a in artists_data:
        if not isinstance(a, dict):
            continue
        artists.append(
            {
                "id": a.get("id"),
                "name": a.get("name"),
            }
        )

    result = {
        "track_id": data.get("id"),
        "track_name": data.get("name"),
        "artists": artists,
    }

    # Cache the result
    cache.set_track_payload(track_id, result)
    return result


def get_artist_neighbors(
    artist_id: str, max_tracks: int = 100
) -> Dict[str, Dict[str, str]]:
    """
    Get neighbors for an artist by fetching their tracks and building connections.

    Returns a dict: {neighbor_artist_id: {track_id: str, track_name: str}}
    """
    track_ids = get_artist_track_ids(artist_id, max_tracks=max_tracks)
    neighbors: Dict[str, Dict[str, str]] = {}

    for tid in track_ids:
        info = get_track(tid)
        track_id = info.get("track_id")
        track_name = info.get("track_name")
        artists_on_track = info.get("artists", []) or []

        ids: List[str] = []
        for a in artists_on_track:
            if not isinstance(a, dict):
                continue
            aid = a.get("id")
            if not aid or aid == artist_id:
                continue
            ids.append(aid)

        # Connect the source artist to all other artists on this track
        for neighbor_id in ids:
            if neighbor_id not in neighbors:
                neighbors[neighbor_id] = {
                    "track_id": track_id,
                    "track_name": track_name,
                }

    return neighbors


