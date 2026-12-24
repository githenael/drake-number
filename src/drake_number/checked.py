"""Read the two artists someone picked from MusicBrainz, and say how sure an answer is.

A route of one or two songs depends only on the two chosen artists' lists of
collaborators. If both lists are complete, the route is in them or it isn't
there. So this module:

* reads an artist's whole catalog from MusicBrainz when someone asks about them,
* saves it with a note of whether everything was read,
* and turns those notes into "checked" or "best so far" for an answer.

"Checked" means every song MusicBrainz lists was read. It can't promise a song
MusicBrainz has never heard of.

MusicBrainz allows one request a second, so one background thread does all the
reading. A search waits a while for it; a longer read carries on and is there
for the next search.
"""
from __future__ import annotations

import json
import logging
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor, wait
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

from . import cache
from . import musicbrainz as mb

logger = logging.getLogger(__name__)

FRESH_SECONDS = 14 * 24 * 60 * 60  # after this an artist is read again and doesn't count as complete
RETRY_SECONDS = 60 * 60  # how long to remember that an artist couldn't be found
MAX_WAITING = 20  # artists queued at once, so nobody can fill the queue
MAX_SHARED_NAMES = 5

_SCHEMA = """
CREATE TABLE IF NOT EXISTS musicbrainz_reads (
    mbid TEXT PRIMARY KEY, read_json TEXT NOT NULL, updated_at REAL NOT NULL
)"""

_lock = threading.Lock()
_current: Tuple[Any, Optional[mb.Collaborations], List[Tuple[str, Dict[str, Any], float]]] = (None, None, [])


# ----- what has been read ------------------------------------------------------
def _save_read(mbid: str, read: Dict[str, Any], at: float) -> None:
    with cache._connect() as conn:
        conn.execute(_SCHEMA)
        conn.execute("INSERT OR REPLACE INTO musicbrainz_reads VALUES (?, ?, ?)",
                     (mbid, json.dumps(read, ensure_ascii=False), at))


def current() -> mb.Collaborations:
    """The shipped data plus everything read since."""
    return _load()[0]


def _load() -> Tuple[mb.Collaborations, List[Tuple[str, Dict[str, Any], float]]]:
    """(combined data, saved reads), reloaded only when something new was saved."""
    global _current
    with cache._connect() as conn:
        conn.execute(_SCHEMA)
        stamp = (cache._db_path(), id(mb.shipped()),
                 *conn.execute("SELECT COUNT(*), MAX(updated_at) FROM musicbrainz_reads").fetchone())
        with _lock:
            if _current[0] == stamp and _current[1] is not None:
                return _current[1], _current[2]
        rows = conn.execute("SELECT mbid, read_json, updated_at FROM musicbrainz_reads ORDER BY mbid").fetchall()
    reads = [(mbid, json.loads(raw), at) for mbid, raw, at in rows]
    base = mb.shipped()
    data = mb.Collaborations()
    data.artists = {m: dict(a) for m, a in base.artists.items()}
    data.pairs = dict(base.pairs)
    for mbid, read, _ in reads:
        for other, name in read["names"].items():
            data.artists.setdefault(other, {"name": name, "spotify": [], "read": None})
        mine = data.artists.setdefault(mbid, {"name": read["name"], "spotify": [], "read": None})
        mine.update(name=read["name"], spotify=list(dict.fromkeys(mine["spotify"] + read["spotify"])))
        if read.get("read"):
            mine["read"] = read["read"]
        for other, song in read["pairs"].items():
            pair = mb._pair(mbid, other)
            if mb._better(song, data.pairs.get(pair)):
                data.pairs[pair] = song
    with _lock:
        _current = (stamp, data, reads)
    return data, reads


def _find_read(artist_id: str) -> Optional[Tuple[str, Dict[str, Any], float]]:
    """The saved read for a Spotify or MusicBrainz id."""
    for mbid, read, at in _load()[1]:
        if read.get("read") and (artist_id == mb.PREFIX + mbid or artist_id in read["spotify"]):
            return mbid, read, at
    return None


def find(artist_id: str) -> str:
    """The name MusicBrainz has for an id, or ''."""
    found = _find_read(artist_id)
    return found[1]["name"] if found else ""


def graph_ids(artist_id: str) -> List[str]:
    """Every id the graph might use for a ``mb:`` artist."""
    artist = current().artists.get(artist_id[len(mb.PREFIX):]) or {"spotify": []}
    return [*artist["spotify"], artist_id]


def _is_complete(read: Dict[str, Any], at: float) -> bool:
    return read["listed"] > 0 and read["missed"] == 0 and time.time() - at < FRESH_SECONDS


# ----- reading -------------------------------------------------------------------
class Reader:
    """Reads artists one at a time on a background thread."""

    def __init__(self, client: Optional[mb.Client] = None, name_of: Optional[Callable[[str], str]] = None):
        self._client = client or mb.Client(attempts=3)
        self._name_of = name_of
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="musicbrainz")
        self._waiting: Dict[str, Future] = {}
        self._problems: Dict[str, Tuple[str, float]] = {}  # artist id -> (why, when)
        self._guard = threading.Lock()

    def ask(self, artist_id: str) -> Optional[Future]:
        """Start reading an artist unless that's been done lately. None means nothing to wait for."""
        with self._guard:
            if artist_id in self._waiting:
                return self._waiting[artist_id]
            why, when = self._problems.get(artist_id, ("", 0.0))
            if why and time.time() - when < RETRY_SECONDS:
                return None
            found = _find_read(artist_id)
            if found and time.time() - found[2] < FRESH_SECONDS:
                return None
            if len(self._waiting) >= MAX_WAITING:
                return None
            job = self._pool.submit(self._read, artist_id)
            self._waiting[artist_id] = job
        job.add_done_callback(lambda _: self._done(artist_id))
        return job

    def _done(self, artist_id: str) -> None:
        with self._guard:
            self._waiting.pop(artist_id, None)

    def wait_for(self, artist_ids: Iterable[str], seconds: float) -> None:
        jobs = [job for job in map(self.ask, artist_ids) if job]
        if jobs:
            wait(jobs, timeout=max(0.0, seconds))

    def _read(self, artist_id: str) -> None:
        try:
            mbid = self._resolve(artist_id)
            if mbid is None:
                self._problems[artist_id] = ("not_listed", time.time())
                return
            data = mb.Collaborations()
            crawler = mb.Crawler(data, self._client, isrc_only=False)
            artist = self._client.fetch(f"artist/{mbid}", inc="url-rels")
            if artist is None:
                self._problems[artist_id] = ("not_listed", time.time())
                return
            listed = crawler._read_songs(
                "count", query=f"arid:{mbid} AND video:false AND (isrc:* OR status:official)")
            spotify = mb.spotify_ids(artist)
            if not mb.is_musicbrainz_id(artist_id) and artist_id not in spotify:
                spotify.append(artist_id)  # matched some other way: keep the match
            _save_read(mbid, {
                "name": artist["name"], "spotify": spotify, "read": crawler.today.isoformat(),
                "listed": listed, "missed": max(0, listed - crawler.max_pages * mb.PAGE),
                "names": {m: a["name"] for m, a in data.artists.items() if m != mbid},
                "pairs": {(b if a == mbid else a): song for (a, b), song in data.pairs.items() if mbid in (a, b)},
            }, time.time())
            self._problems.pop(artist_id, None)
        except Exception as exc:  # busy or down: say so, and try again on a later search
            logger.warning(f"MusicBrainz read failed for {artist_id}: {exc}")
            self._problems[artist_id] = ("failed", time.time() - RETRY_SECONDS + 60)

    def find_by_name(self, name: str, seconds: float) -> Optional[str]:
        """The ``mb:`` id for an artist's name, preferring one we already have songs for."""
        data = current()
        degree = None
        known = [m for m, a in data.artists.items() if mb.plain(a["name"]) == mb.plain(name)]
        if len(known) > 1:
            degree = data.degrees()
            known.sort(key=lambda m: -degree[m])
        if known:
            return mb.PREFIX + known[0]
        crawler = mb.Crawler(mb.Collaborations(), self._client)
        try:
            mbid = self._pool.submit(crawler.find_seed, name).result(timeout=seconds)
        except Exception as exc:
            logger.info(f"MusicBrainz name search unfinished: {exc!r}")
            return None
        return mb.PREFIX + mbid if mbid else None

    def _resolve(self, artist_id: str) -> Optional[str]:
        """The MusicBrainz artist for a Spotify id: by their Spotify link, or an unmistakable name."""
        if mb.is_musicbrainz_id(artist_id):
            return artist_id[len(mb.PREFIX):]
        for mbid, artist in current().artists.items():
            if artist_id in artist["spotify"]:
                return mbid
        link = self._client.fetch("url", resource=f"https://open.spotify.com/artist/{artist_id}", inc="artist-rels")
        for relation in (link or {}).get("relations", []):
            if relation.get("artist") and not relation.get("ended"):
                return relation["artist"]["id"]
        name = self._name_of(artist_id) if self._name_of else ""
        if not name:
            return None
        safe = name.replace("\\", "").replace('"', "")
        reply = self._client.fetch("artist", query=f'artist:"{safe}"', limit=10) or {}
        exact = [a["id"] for a in reply.get("artists", []) if mb.plain(a["name"]) == mb.plain(name)]
        return exact[0] if len(exact) == 1 else None  # two people with one name: don't guess

    def join_shared_names(self, names: Iterable[str], seconds: float) -> bool:
        """Look up the Spotify links of MusicBrainz artists (by ``mb:`` id), so routes can go through them.

        For a middle artist whose song with one side came from Spotify and with
        the other side from MusicBrainz. True if any link was found in time.
        """
        artists = current().artists
        ids = [n[len(mb.PREFIX):] for n in names]
        ids = [m for m in ids if not (artists.get(m) or {}).get("read")][:MAX_SHARED_NAMES]

        def look_up() -> bool:
            found = False
            for mbid in ids:
                artist = self._client.fetch(f"artist/{mbid}", inc="url-rels")
                if artist and mb.spotify_ids(artist):
                    _save_read(mbid, {"name": artist["name"], "spotify": mb.spotify_ids(artist), "names": {}, "pairs": {}},
                               time.time())
                    found = True
            return found

        if not ids:
            return False
        try:
            return self._pool.submit(look_up).result(timeout=max(0.0, seconds))
        except Exception as exc:  # slow or down: the answer just stays "best so far"
            logger.info(f"MusicBrainz link lookup unfinished: {exc!r}")
            return False

    # ----- how sure are we? -----
    def state(self, artist_id: str) -> Dict[str, Any]:
        """How much of one artist has been read."""
        found = _find_read(artist_id)
        if found:
            _, read, at = found
            how = "read" if _is_complete(read, at) else "partly"
            return {"state": how, "songs": read["listed"] - read["missed"], "read_on": read["read"]}
        if artist_id in self._waiting:
            return {"state": "reading"}
        return {"state": self._problems.get(artist_id, ("failed", 0))[0]}

    def coverage(self, source: Dict[str, str], target: Dict[str, str], steps: int) -> Dict[str, Any]:
        """Whether an answer of ``steps`` songs (0: none found) is settled, and what we know about each artist.

        One song: it exists, nothing is shorter. Two: settled if either list is
        complete, since a song together would be on both. Three: needs both.
        Longer routes also depend on everyone in between, so they never are.
        """
        artists = [{"name": a.get("name") or "", **self.state(a["id"])} for a in (source, target)]
        complete = sum(a["state"] == "read" for a in artists)
        return {"checked": steps == 1 or (steps == 2 and complete >= 1) or (steps == 3 and complete == 2),
                "artists": artists}


_reader: Optional[Reader] = None


def start(name_of: Optional[Callable[[str], str]] = None) -> None:
    global _reader
    _reader = Reader(name_of=name_of)


def reader() -> Optional[Reader]:
    """The app's reader, or None when it's off (sample data, tests)."""
    return _reader
