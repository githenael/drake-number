import os
import random
import time
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

import requests

from . import cache


def _normalize_include_groups(include_groups: str) -> str:
    """
    Normalize include_groups string by splitting, stripping whitespace, sorting, and joining.
    
    This ensures equivalent strings like "album, single" and "single,album" produce
    the same normalized result for consistent caching and comparison.
    
    Args:
        include_groups: Comma-separated string of album types
        
    Returns:
        Normalized comma-separated string (sorted, no extra whitespace)
    """
    if not include_groups:
        return ""
    parts = [part.strip() for part in include_groups.split(",") if part.strip()]
    return ",".join(sorted(parts))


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

# Global request configuration
_request_delay: float = float(os.getenv("SPOTIFY_REQUEST_DELAY", "0.2"))
_debug_http: bool = False
_last_request_time: float = 0.0

# Stats tracking for progressive widening
_api_call_count: int = 0
_rate_limit_count: int = 0


def reset_stats() -> None:
    """Reset API call and rate limit counters."""
    global _api_call_count, _rate_limit_count
    _api_call_count = 0
    _rate_limit_count = 0


def get_stats() -> Dict[str, int]:
    """Get current API call and rate limit stats."""
    return {
        "api_calls": _api_call_count,
        "rate_limits": _rate_limit_count,
    }


def set_request_delay(delay: float) -> None:
    """Set the minimum delay between Spotify API requests (in seconds)."""
    global _request_delay
    _request_delay = delay


def set_debug_http(enabled: bool) -> None:
    """Enable/disable HTTP debug logging."""
    global _debug_http
    _debug_http = enabled


def _spotify_request(
    method: str,
    url: str,
    max_retries: int = 5,
    **kwargs: Any,
) -> requests.Response:
    """
    Centralized HTTP request helper for Spotify API with throttling, rate limiting,
    and retry logic.

    Features:
    - Global throttling (minimum delay between requests)
    - 429 rate limit handling with Retry-After header
    - 5xx/timeout handling with exponential backoff
    - Max 5 retries
    - Debug logging

    Raises SpotifyFetchFailed if all retries are exhausted.
    """
    global _last_request_time

    endpoint = url.split("/")[-1] if "/" in url else url
    retry_count = 0

    while retry_count <= max_retries:
        # Enforce global throttle
        elapsed = time.time() - _last_request_time
        if elapsed < _request_delay:
            sleep_time = _request_delay - elapsed
            if _debug_http:
                print(f"[HTTP] Throttle: sleeping {sleep_time:.3f}s before {endpoint}")
            time.sleep(sleep_time)

        _last_request_time = time.time()

        try:
            global _api_call_count
            _api_call_count += 1

            if method.upper() == "GET":
                response = requests.get(url, timeout=10, **kwargs)
            elif method.upper() == "POST":
                response = requests.post(url, timeout=10, **kwargs)
            else:
                raise ValueError(f"Unsupported HTTP method: {method}")

            # Success
            if response.status_code < 400:
                if _debug_http:
                    print(f"[HTTP] {endpoint}: {response.status_code} (retries={retry_count})")
                return response

            # 429 Rate limiting - use Retry-After header
            if response.status_code == 429:
                retry_after_raw = response.headers.get("Retry-After")
                
                # Parse Retry-After header
                try:
                    if retry_after_raw is not None:
                        retry_after_seconds = int(retry_after_raw)
                    else:
                        retry_after_seconds = None
                except (ValueError, TypeError):
                    retry_after_seconds = None

                # Fallback to exponential backoff if header missing/invalid
                if retry_after_seconds is None:
                    retry_after_seconds = 2 ** retry_count  # 1, 2, 4, 8, 16
                    if _debug_http:
                        print(
                            f"[HTTP] {endpoint}: 429 rate limited, "
                            f"Retry-After header missing/invalid, using exponential backoff: {retry_after_seconds}s"
                        )
                else:
                    if _debug_http:
                        print(
                            f"[HTTP] {endpoint}: 429 rate limited, "
                            f"Retry-After header: {retry_after_raw} -> {retry_after_seconds}s"
                        )

                # Track rate limit incidents
                global _rate_limit_count
                _rate_limit_count += 1

                # Warn if Retry-After is getting high (approaching our threshold)
                if retry_after_seconds >= 30 and retry_after_seconds < 60:
                    print(
                        f"\n⚠️  WARNING: Rate limit Retry-After={retry_after_seconds}s is high. "
                        f"If it reaches 60s, the search will abort. Consider using --refresh-cache=false "
                        f"or waiting before continuing.\n"
                    )
                elif retry_after_seconds >= 10 and retry_after_seconds < 30:
                    if _rate_limit_count <= 3:  # Only warn for first few incidents
                        print(
                            f"⚠️  Rate limit warning: Retry-After={retry_after_seconds}s. "
                            f"Rate limit incidents: {_rate_limit_count}\n"
                        )

                # Fail fast: if wait time >= 60 seconds, abort immediately (don't sleep)
                if retry_after_seconds >= 60:
                    raise SpotifyRateLimited(retry_after_seconds, endpoint)

                jitter = random.uniform(0, 0.25)
                sleep_time = retry_after_seconds + jitter

                if retry_count < max_retries:
                    if _debug_http:
                        print(
                            f"[HTTP] {endpoint}: 429 rate limited, "
                            f"sleeping {sleep_time:.3f}s (retry {retry_count + 1}/{max_retries})"
                        )
                    time.sleep(sleep_time)
                    retry_count += 1
                    continue
                else:
                    raise SpotifyFetchFailed(
                        endpoint,
                        response.status_code,
                        f"Rate limited after {max_retries} retries",
                    )

            # 5xx errors - exponential backoff with jitter
            if 500 <= response.status_code < 600:
                if retry_count < max_retries:
                    base_delay = 2 ** retry_count  # 1s, 2s, 4s, 8s, 16s
                    jitter = random.uniform(0, 0.5)
                    sleep_time = base_delay + jitter

                    if _debug_http:
                        print(
                            f"[HTTP] {endpoint}: {response.status_code} server error, "
                            f"sleeping {sleep_time:.3f}s (retry {retry_count + 1}/{max_retries})"
                        )
                    time.sleep(sleep_time)
                    retry_count += 1
                    continue
                else:
                    raise SpotifyFetchFailed(
                        endpoint,
                        response.status_code,
                        f"Server error after {max_retries} retries",
                    )

            # Other 4xx errors - don't retry, raise immediately
            raise SpotifyFetchFailed(
                endpoint,
                response.status_code,
                response.text[:200] if response.text else "Unknown error",
            )

        except requests.Timeout as exc:
            if retry_count < max_retries:
                base_delay = 2 ** retry_count
                jitter = random.uniform(0, 0.5)
                sleep_time = base_delay + jitter

                if _debug_http:
                    print(
                        f"[HTTP] {endpoint}: timeout, "
                        f"sleeping {sleep_time:.3f}s (retry {retry_count + 1}/{max_retries})"
                    )
                time.sleep(sleep_time)
                retry_count += 1
                continue
            else:
                raise SpotifyFetchFailed(endpoint, None, f"Request timeout: {exc}") from exc

        except requests.RequestException as exc:
            if retry_count < max_retries:
                base_delay = 2 ** retry_count
                jitter = random.uniform(0, 0.5)
                sleep_time = base_delay + jitter

                if _debug_http:
                    print(
                        f"[HTTP] {endpoint}: network error, "
                        f"sleeping {sleep_time:.3f}s (retry {retry_count + 1}/{max_retries})"
                    )
                time.sleep(sleep_time)
                retry_count += 1
                continue
            else:
                raise SpotifyFetchFailed(endpoint, None, f"Network error: {exc}") from exc

    # Should never reach here, but just in case
    raise SpotifyFetchFailed(endpoint, None, f"Exhausted {max_retries} retries")


class SpotifyAuthError(RuntimeError):
    """Raised when Spotify authentication fails."""


class SpotifyAPIError(RuntimeError):
    """Raised when Spotify Web API returns an error response."""


class SpotifyFetchFailed(RuntimeError):
    """Raised when Spotify API requests fail after exhausting retries."""

    def __init__(self, endpoint: str, status: Optional[int], message: str):
        self.endpoint = endpoint
        self.status = status
        self.message = message
        super().__init__(f"Spotify API request failed: {endpoint} (status={status}): {message}")


class SpotifyRateLimited(RuntimeError):
    """Raised when Spotify rate limits require a wait time exceeding the fail-fast threshold."""

    def __init__(self, retry_after_seconds: int, endpoint: str):
        self.retry_after_seconds = retry_after_seconds
        self.endpoint = endpoint
        super().__init__(
            f"Rate limited by Spotify on {endpoint}. Retry-After={retry_after_seconds}s. "
            f"Search aborted; results would be incomplete."
        )


# Global credential override (for manual switching)
_override_client_id: Optional[str] = None
_override_client_secret: Optional[str] = None


def set_client_credentials(client_id: Optional[str] = None, client_secret: Optional[str] = None) -> None:
    """
    Manually set client credentials to override environment variables.
    
    This allows switching between different Spotify app credentials manually.
    Set both to None to clear the override and use environment variables again.
    
    WARNING: This is for manual switching only. Do not implement automatic
    credential rotation as it may violate Spotify's terms of service.
    """
    global _override_client_id, _override_client_secret
    _override_client_id = client_id
    _override_client_secret = client_secret
    # Clear token cache when credentials change
    global _token_cache
    _token_cache = _TokenCache()


def _get_client_credentials() -> tuple[str, str]:
    # Check for manual override first
    if _override_client_id and _override_client_secret:
        return _override_client_id, _override_client_secret
    
    # Try to get from environment
    client_id = os.getenv("SPOTIFY_CLIENT_ID")
    client_secret = os.getenv("SPOTIFY_CLIENT_SECRET")

    if not client_id or not client_secret:
        raise SpotifyAuthError(
            "Missing SPOTIFY_CLIENT_ID or SPOTIFY_CLIENT_SECRET in environment. "
            "Use --credentials flag to specify which credential set to use."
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
        response = _spotify_request(
            "POST",
            SPOTIFY_TOKEN_URL,
            data={"grant_type": "client_credentials"},
            auth=(client_id, client_secret),
        )
    except SpotifyFetchFailed as exc:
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
        response = _spotify_request(
            "GET",
            SPOTIFY_SEARCH_URL,
            headers=_auth_headers(),
            params=params,
        )
    except SpotifyFetchFailed as exc:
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
        # Extract image URL from images array (first image if available)
        images = item.get("images", [])
        image_url = images[0].get("url") if images and len(images) > 0 else None
        results.append(
            {
                "id": item.get("id"),
                "name": item.get("name"),
                "popularity": item.get("popularity", 0),
                "image_url": image_url,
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
        response = _spotify_request(
            "GET",
            url,
            headers=_auth_headers(),
            params=params,
        )
    except SpotifyFetchFailed as exc:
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
    include_groups: str = "album,single,appears_on,compilation",
    market: str = "US",
    max_albums: Optional[int] = None,
) -> List[str]:
    """
    Return album IDs for an artist for the given market.

    Follows Spotify pagination until there are no more pages, or until it has
    ``max_albums`` of them.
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
            response = _spotify_request(
                "GET",
                url,
                headers=_auth_headers(),
                params=params,
            )
        except SpotifyFetchFailed as exc:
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
        if max_albums is not None and len(album_ids) >= max_albums:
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
            response = _spotify_request(
                "GET",
                url,
                headers=_auth_headers(),
                params=params,
            )
        except SpotifyFetchFailed as exc:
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


def _shared_songs_on_albums(album_ids: List[str], artist_id: str, market: str = "US") -> Dict[str, List[str]]:
    """The songs on each album where ``artist_id`` is credited with someone else.

    Reads 20 albums per request. Song details come back with the album, so they
    are saved too and don't need a second request. Raises SpotifyAPIError if
    Spotify won't serve albums in batches.
    """
    found: Dict[str, List[str]] = {}
    missing: List[str] = []
    for album_id in album_ids:
        cached = cache.get_album_tracks(f"{album_id}|{artist_id}")
        if cached is not None:
            found[album_id] = cached[0]
        else:
            missing.append(album_id)

    for start in range(0, len(missing), 20):
        batch = missing[start : start + 20]
        try:
            response = _spotify_request(
                "GET",
                SPOTIFY_ALBUMS_URL,
                headers=_auth_headers(),
                params={"ids": ",".join(batch), "market": market},
            )
        except SpotifyFetchFailed as exc:
            raise SpotifyAPIError(f"Failed to call Spotify albums API: {exc}") from exc
        if response.status_code != 200:
            raise SpotifyAPIError(f"Spotify albums endpoint returned {response.status_code}")

        payloads: Dict[str, Dict[str, Any]] = {}
        for album in response.json().get("albums") or []:
            if not isinstance(album, dict) or not album.get("id"):
                continue
            page = album.get("tracks") or {}
            shared: List[str] = []
            for item in page.get("items") or []:
                ids = [a.get("id") for a in (item or {}).get("artists") or []]
                if item and item.get("id") and artist_id in ids and len(ids) > 1:
                    shared.append(item["id"])
                    payloads[item["id"]] = _transform_track_to_simplified({**item, "album": album})
            if page.get("next"):  # over 50 songs: take the rest as they are, checked later
                first = {t.get("id") for t in page.get("items") or [] if t}
                shared += [t for t in get_album_track_ids(album["id"], market=market) if t not in first]
            found[album["id"]] = shared
            cache.set_album_tracks(f"{album['id']}|{artist_id}", shared)
        if payloads:
            cache.set_track_payloads_batch(payloads)
    return found


def track_list_key(artist_id: str, include_groups: str, max_tracks: int, market: str = "US") -> str:
    """Name a saved song list by what was asked for, so a short list never answers a longer request."""
    return f"{artist_id}|{_normalize_include_groups(include_groups)}|{max_tracks}|{market.upper()}"


def get_artist_track_ids(
    artist_id: str,
    max_tracks: int = 100,
    market: str = "US",
    include_groups: str = "album,single,appears_on,compilation",
    refresh_cache: bool = False,
) -> List[str]:
    """
    Songs that can link an artist to others: their top tracks, then every song
    on their releases (and on releases they feature on) that credits someone
    else too, up to ``max_tracks``.

    Solo songs, and other people's songs on albums the artist appears on, don't
    use up the limit. If Spotify won't serve albums in batches, falls back to
    reading them one at a time, where every song counts.

    Args:
        refresh_cache: If True, bypass cache and fetch fresh data from Spotify.
    """
    key = track_list_key(artist_id, include_groups, max_tracks, market)
    if not refresh_cache:
        cached = cache.get_artist_tracks(key, ttl_seconds=cache.SONGS_TTL_SECONDS)
        if cached is not None:
            return cached[0][:max_tracks]

    # dict, not set: keeps the order they were found in
    result = dict.fromkeys(get_artist_top_track_ids(artist_id, market=market))

    if len(result) < max_tracks:
        album_ids = list(dict.fromkeys(get_artist_album_ids(
            artist_id,
            include_groups=include_groups,
            market=market,
            max_albums=max_tracks,
        )))[:max_tracks]
        try:
            shared = _shared_songs_on_albums(album_ids, artist_id, market)
            for album_id in album_ids:
                result.update(dict.fromkeys(shared.get(album_id, [])))
        except SpotifyAPIError:
            for album_id in album_ids:
                result.update(dict.fromkeys(get_album_track_ids(album_id, market=market)))
                if len(result) >= max_tracks:
                    break

    track_ids = list(result)[:max_tracks]
    cache.set_artist_tracks(key, track_ids)
    return track_ids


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
            response = _spotify_request(
                "GET",
                url,
                headers=_auth_headers(),
                params=params,
            )
        except SpotifyFetchFailed as exc:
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

    Returns a dict with keys: id, name, image_url.
    """
    url = f"{SPOTIFY_ARTISTS_URL}/{artist_id}"

    try:
        response = _spotify_request(
            "GET",
            url,
            headers=_auth_headers(),
        )
    except SpotifyFetchFailed as exc:
        raise SpotifyAPIError(f"Failed to call Spotify artist API: {exc}") from exc

    if response.status_code != 200:
        raise SpotifyAPIError(
            f"Spotify artist endpoint returned {response.status_code}: {response.text}"
        )

    data = response.json()
    # Get first image URL if available
    images = data.get("images", [])
    image_url = images[0].get("url") if images and len(images) > 0 else None
    
    return {
        "id": data.get("id"),
        "name": data.get("name"),
        "image_url": image_url,
    }


def _transform_track_to_simplified(track_data: Dict[str, Any]) -> Dict[str, Any]:
    """
    Transform a full Spotify track object to our simplified Track shape.
    """
    artists_data = track_data.get("artists", []) if isinstance(track_data, dict) else []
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

    # Extract album cover art (first image from album.images)
    album = track_data.get("album") if isinstance(track_data, dict) else None
    album_images = album.get("images", []) if isinstance(album, dict) else []
    album_cover_url = album_images[0].get("url") if album_images and len(album_images) > 0 else None

    return {
        "track_id": track_data.get("id"),
        "track_name": track_data.get("name"),
        "artists": artists,
        "album_cover_url": album_cover_url,
    }


def get_tracks_batch(track_ids: List[str]) -> List[Dict[str, Any]]:
    """
    Fetch tracks in batch, using cache for hits and only requesting missing IDs.

    Returns tracks in the same order as input track_ids.
    Each track has the simplified structure:
    {
        "track_id": str,
        "track_name": str,
        "artists": [{"id": str, "name": str}, ...],
    }
    """
    if not track_ids:
        return []

    # Check cache for all track IDs
    cached_tracks: Dict[str, Dict[str, Any]] = {}
    missing_ids: List[str] = []

    for tid in track_ids:
        cached = cache.get_track_payload(tid)
        if cached is not None:
            cached_tracks[tid] = cached
        else:
            missing_ids.append(tid)

    # Debug logging
    if _debug_http:
        print(f"[HTTP] get_tracks_batch: cached_tracks={len(cached_tracks)}, missing_tracks={len(missing_ids)}")

    # If all were cached, return in order
    if not missing_ids:
        return [cached_tracks[tid] for tid in track_ids]

    # Fetch missing tracks in batches of 50
    fetched_tracks: Dict[str, Dict[str, Any]] = {}
    url = f"{SPOTIFY_TRACKS_URL}"
    batch_count = 0

    for i in range(0, len(missing_ids), 50):
        batch = missing_ids[i : i + 50]
        params = {"ids": ",".join(batch)}
        batch_count += 1

        if _debug_http:
            print(f"[HTTP] get_tracks_batch: batch_request={batch_count}, batch_size={len(batch)}")

        try:
            response = _spotify_request(
                "GET",
                url,
                headers=_auth_headers(),
                params=params,
            )
        except SpotifyFetchFailed as exc:
            raise SpotifyAPIError(
                f"Failed to call Spotify tracks API: {exc}"
            ) from exc

        if response.status_code != 200:
            raise SpotifyAPIError(
                f"Spotify tracks endpoint returned {response.status_code}: {response.text}"
            )

        data = response.json()
        batch_tracks = data.get("tracks", []) if isinstance(data, dict) else []

        # Collect all tracks from this batch for caching
        batch_payloads: Dict[str, Dict[str, Any]] = {}
        
        for track_data in batch_tracks:
            if not isinstance(track_data, dict):
                continue
            track_id = track_data.get("id")
            if not track_id:
                continue

            # Transform to simplified shape
            simplified = _transform_track_to_simplified(track_data)
            fetched_tracks[track_id] = simplified
            batch_payloads[track_id] = simplified

        # Batch cache writes for this API batch (all in one transaction)
        if batch_payloads:
            cache.set_track_payloads_batch(batch_payloads)

    # Debug logging for final counts
    if _debug_http:
        print(f"[HTTP] get_tracks_batch: fetched_tracks={len(fetched_tracks)}, batch_requests={batch_count}")

    # Return tracks in the same order as input, using cached or fetched
    result: List[Dict[str, Any]] = []
    for tid in track_ids:
        if tid in cached_tracks:
            result.append(cached_tracks[tid])
        elif tid in fetched_tracks:
            result.append(fetched_tracks[tid])
        else:
            # Track not found in API response (shouldn't happen, but handle gracefully)
            result.append(
                {
                    "track_id": tid,
                    "track_name": "",
                    "artists": [],
                }
            )

    return result


def get_track(track_id: str) -> Dict[str, Any]:
    """
    Fetch a single track and return a simplified structure.

    This is a convenience wrapper around get_tracks_batch for single tracks.
    For multiple tracks, use get_tracks_batch instead.

    {
        "track_id": str,
        "track_name": str,
        "artists": [{"id": str, "name": str}, ...],
    }
    """
    results = get_tracks_batch([track_id])
    return results[0] if results else {"track_id": track_id, "track_name": "", "artists": []}


def get_artist_neighbors(
    artist_id: str,
    max_tracks: int = 100,
    include_groups: str = "album,single,appears_on,compilation",
    market: str = "US",
    refresh_cache: bool = False,
) -> Dict[str, Dict[str, Any]]:
    """
    Get neighbors for an artist by fetching their tracks and building connections.
    
    Uses cache if available (unless refresh_cache=True). If not cached, computes
    neighbors and stores them in cache.

    Returns a dict: {neighbor_artist_id: {track_id, track_name, cover_url, neighbor_name, neighbor_image}}
    """
    # Normalize include_groups for consistent caching
    normalized_include_groups = _normalize_include_groups(include_groups)
    
    # Check cache first (unless refresh_cache is True)
    if not refresh_cache:
        from .storage_factory import get_neighbor_store
        neighbor_store = get_neighbor_store()
        cached_neighbors = neighbor_store.get_artist_neighbors(
            artist_id=artist_id,
            include_groups=normalized_include_groups,
            max_tracks=max_tracks,
            market=market,
            algo_version=cache.ALGO_VERSION,
            ttl_seconds=cache.SONGS_TTL_SECONDS,
        )
        if cached_neighbors is not None:
            return cached_neighbors
    
    # Not in cache or refresh_cache=True - compute neighbors
    track_ids = get_artist_track_ids(
        artist_id,
        max_tracks=max_tracks,
        include_groups=normalized_include_groups,
        market=market,
        refresh_cache=refresh_cache,
    )
    if not track_ids:
        return {}

    # Fetch all tracks in batch (uses cache and only requests missing ones)
    tracks = get_tracks_batch(track_ids)
    neighbors: Dict[str, Dict[str, Any]] = {}
    
    # Track which neighbor artists we need to fetch image/name for
    neighbor_ids_to_enrich: List[str] = []

    for info in tracks:
        track_id = info.get("track_id")
        track_name = info.get("track_name")
        cover_url = info.get("album_cover_url")  # Get cover URL from track
        artists_on_track = info.get("artists", []) or []

        # Verify the source artist is actually on this track
        # (needed because we might fetch tracks from albums where artist appears_on)
        # IMPORTANT: We need to verify this with both ID and name matching to catch potential
        # data quality issues where IDs might be incorrect or missing
        artist_ids_on_track: List[str] = []
        artist_names_on_track: Dict[str, str] = {}  # Map artist_id -> name
        source_is_on_track = False
        
        for a in artists_on_track:
            if not isinstance(a, dict):
                continue
            aid = a.get("id")
            aname = a.get("name")
            if not aid:
                continue
            artist_ids_on_track.append(aid)
            if aname:
                artist_names_on_track[aid] = aname
            
            # Check if this artist matches the source (by ID)
            if aid == artist_id:
                source_is_on_track = True

        # Only process tracks where the source artist is actually listed with a valid ID
        # This is a critical check - if the source artist isn't in the track's artist list,
        # we shouldn't create any connections from this track
        if not source_is_on_track:
            continue
        
        # Additional validation: Ensure we have valid artist data
        # If any artist is missing an ID, we can't reliably create connections
        if len(artist_ids_on_track) < 2:
            # Need at least 2 artists (source + at least one neighbor) to create connections
            continue

        # Connect the source artist to all other artists on this track
        # IMPORTANT: Prefer tracks with fewer artists (more direct collaborations).
        # If we've already seen this neighbor, only update if the current track has
        # fewer artists (indicating a more direct collaboration).
        # 
        # Additional safety: Skip tracks with too many artists (likely compilations
        # or "various artists" albums that might have incorrect metadata)
        num_artists_on_track = len(artist_ids_on_track)
        if num_artists_on_track > 10:
            # Skip tracks with more than 10 artists - likely compilations with unreliable data
            continue
        
        # Double-check: Verify source artist is actually in the list we're processing
        # This is a defensive check to catch any edge cases where validation might have passed incorrectly
        if artist_id not in artist_ids_on_track:
            # This should never happen if source_is_on_track is True, but be defensive
            continue
        
        for neighbor_id in artist_ids_on_track:
            if neighbor_id == artist_id:
                continue
            
            # Validate neighbor has valid ID (should always be true, but be defensive)
            if not neighbor_id:
                continue
            
            neighbor_name = artist_names_on_track.get(neighbor_id, neighbor_id)
            
            # If we haven't seen this neighbor, add it
            if neighbor_id not in neighbors:
                neighbors[neighbor_id] = {
                    "track_id": track_id,
                    "track_name": track_name,
                    "cover_url": cover_url,
                    "neighbor_name": neighbor_name,
                    "neighbor_image": None,  # Will be fetched below if needed
                    "_artist_count": num_artists_on_track,  # Track for future comparisons
                }
                neighbor_ids_to_enrich.append(neighbor_id)
            else:
                # We've seen this neighbor before - only update if current track is more direct
                # (has fewer artists = more direct collaboration)
                # Store the track artist count for comparison (we'll need to track this)
                existing_track_artists_count = neighbors[neighbor_id].get("_artist_count", float('inf'))
                if num_artists_on_track < existing_track_artists_count:
                    # Current track has fewer artists - prefer this more direct collaboration
                    neighbors[neighbor_id] = {
                        "track_id": track_id,
                        "track_name": track_name,
                        "cover_url": cover_url,
                        "neighbor_name": neighbor_name,
                        "neighbor_image": neighbors[neighbor_id].get("neighbor_image"),  # Preserve image
                        "_artist_count": num_artists_on_track,  # Track for future comparisons
                    }
    
    # Fetch artist images for neighbors (batch fetch if possible, or individual)
    # We'll fetch them lazily - for now, we can try to get from cache or make minimal calls
    # For performance, we can batch fetch artist info, but for now let's keep it simple
    # and fetch images only if we have a small number of neighbors
    if neighbor_ids_to_enrich and len(neighbor_ids_to_enrich) <= 20:
        # Fetch artist images for a reasonable number of neighbors
        for neighbor_id in neighbor_ids_to_enrich:
            try:
                artist_info = get_artist(neighbor_id)
                if artist_info:
                    neighbors[neighbor_id]["neighbor_image"] = artist_info.get("image_url")
                    # Update name if we got a better one from get_artist
                    if artist_info.get("name"):
                        neighbors[neighbor_id]["neighbor_name"] = artist_info.get("name")
            except Exception:
                # If we can't fetch artist info, continue with what we have
                pass
    
    # Clean up internal tracking field before returning/caching
    for neighbor_id in neighbors:
        neighbors[neighbor_id].pop("_artist_count", None)
    
    # Store in cache
    from .storage_factory import get_neighbor_store
    neighbor_store = get_neighbor_store()
    neighbor_store.set_artist_neighbors(
        artist_id=artist_id,
        include_groups=normalized_include_groups,
        max_tracks=max_tracks,
        market=market,
        neighbors=neighbors,
        algo_version=cache.ALGO_VERSION,
    )

    return neighbors


