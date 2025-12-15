import os
import time
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

import requests


SPOTIFY_TOKEN_URL = "https://accounts.spotify.com/api/token"
SPOTIFY_SEARCH_URL = "https://api.spotify.com/v1/search"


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


def search_artist(name: str, limit: int = 5) -> List[Dict[str, Any]]:
    """
    Search for artists by name.

    Returns a list of dicts with keys: id, name, popularity.
    Raises SpotifyAPIError on non-200 responses.
    """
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

    return results


