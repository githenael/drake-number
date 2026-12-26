"""Sample artists and songs, for tests and for trying the site offline (``PROVIDER=mock``)."""
import json
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import musicbrainz as mb
from .puzzles import Artist, Pair
from .world import World

FILE = Path(__file__).parent.parent.parent / "tests" / "fixtures" / "mock_data.json"


@lru_cache(maxsize=1)
def _data() -> Dict[str, Any]:
    return json.loads(FILE.read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def world() -> World:
    data = mb.Collaborations()
    for a in _data()["artists"]:
        data.artists[a["id"]] = {"name": a["name"], "spotify": [a["id"]], "read": None}
    for a, neighbors in _data()["neighbors"].items():
        for b, song in neighbors.items():
            data.pairs[mb._pair(a, b)] = {"song": song["track_name"], "recording": song["track_id"], "artists": 2}
    return World.from_collaborations(data)


def search(name: str, limit: int) -> List[Dict[str, Any]]:
    """Artists with ``name`` in theirs: an exact match first, then the best known."""
    want = name.strip().lower()
    found = [a for a in _data()["artists"] if want in a["name"].lower()]
    return sorted(found, key=lambda a: (a["name"].lower() != want, -a["popularity"]))[:limit]


def artist(artist_id: str) -> Optional[Dict[str, Any]]:
    return next((a for a in _data()["artists"] if a["id"] == artist_id), None)


def song_popularity(track_id: str) -> Optional[int]:
    return _data()["tracks"].get(track_id[len(mb.PREFIX):], {}).get("popularity")


def puzzles(today: str) -> Dict[str, Pair]:
    """Today's puzzle and yesterday's, so tests know who's in them."""
    yesterday = (date.fromisoformat(today) - timedelta(1)).isoformat()
    taylor, kendrick, weeknd = (Artist(name, id, "sample") for name, id in (
        ("Taylor Swift", "artist-taylor"), ("Kendrick Lamar", "artist-kendrick"), ("The Weeknd", "artist-weeknd")))
    return {today: (taylor, weeknd), yesterday: (kendrick, weeknd)}
