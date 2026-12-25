"""Check the two artists someone picked against MusicBrainz, and say how sure an answer is.

A route of one or two songs depends only on the two chosen artists, so it can be
settled with a few requests:

1. Did they make a song together? One request asks for songs crediting both.
2. Does anyone have a song with each of them? Read the smaller of the two
   catalogs, then ask for the other artist's songs with any of those people.

What each step finds is saved, along with the fact that it was finished. That
turns an answer into "checked" or "best so far". "Checked" covers what
MusicBrainz lists. It can't promise a song MusicBrainz has never heard of.

MusicBrainz allows one request a second, so one background thread does all of
it. A search waits a while; a longer check carries on for the next search.
"""
from __future__ import annotations

import json
import logging
import threading
import time
from datetime import date
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Dict, Iterable, List, Optional, Set, Tuple

from . import cache
from . import musicbrainz as mb

logger = logging.getLogger(__name__)

FRESH_SECONDS = 14 * 24 * 60 * 60  # after this a check is done again
RETRY_SECONDS = 60  # how soon to try again after MusicBrainz was busy
MAX_WAITING = 20  # checks queued at once, so nobody can fill the queue
PEOPLE_PER_REQUEST = 40
MAX_SHARED_NAMES = 5
SEARCH_LIMIT = 500  # MusicBrainz won't return more results than this for one search
MAX_SLICES = 40
RELEASED = "video:false AND (isrc:* OR status:official)"

_SCHEMA = (
    # What we learned about an artist. full_at: when their whole catalog was read, or null.
    # guessed: 1 if they were matched to Spotify by name alone, so it may be someone else.
    "CREATE TABLE IF NOT EXISTS mb_artists (mbid TEXT PRIMARY KEY, name TEXT, spotify TEXT, full_at REAL, guessed INTEGER)",
    "CREATE TABLE IF NOT EXISTS mb_pairs (a TEXT, b TEXT, song TEXT, PRIMARY KEY (a, b))",
    # When each question about two artists was answered, or null.
    "CREATE TABLE IF NOT EXISTS mb_checks (a TEXT, b TEXT, direct_at REAL, shared_at REAL, PRIMARY KEY (a, b))",
)

_lock = threading.Lock()
_version = 0  # goes up when anything is saved
_current: Tuple[Any, Optional[mb.Collaborations]] = (None, None)


# ----- what we know -------------------------------------------------------------
def _db():
    return cache._connect()


def _save(data: mb.Collaborations, full: Optional[str] = None, guessed: bool = False) -> None:
    """Add artists and songs to what's saved. ``full``: an artist whose whole catalog this is."""
    global _version
    known = current()
    with _db() as conn:
        for line in _SCHEMA:
            conn.execute(line)
        for mbid, a in data.artists.items():
            old = known.artists.get(mbid) or {"spotify": []}
            conn.execute(
                "INSERT INTO mb_artists VALUES (?, ?, ?, ?, ?) ON CONFLICT(mbid) DO UPDATE SET "
                "name = excluded.name, spotify = excluded.spotify, full_at = COALESCE(excluded.full_at, full_at), "
                "guessed = MAX(guessed, excluded.guessed)",
                (mbid, a["name"], json.dumps(list(dict.fromkeys(old["spotify"] + a["spotify"]))),
                 time.time() if mbid == full else None, int(guessed)))
        for pair, song in data.pairs.items():
            if mb._better(song, known.pairs.get(pair)):
                conn.execute("INSERT OR REPLACE INTO mb_pairs VALUES (?, ?, ?)",
                             (*pair, json.dumps(song, ensure_ascii=False)))
    with _lock:
        _version += 1


def current() -> mb.Collaborations:
    """The shipped data plus everything found since."""
    global _current
    base = mb.shipped()
    with _lock:
        stamp = (cache._db_path(), base, _version)  # base itself: an id() can be reused
        if _current[0] == stamp and _current[1] is not None:
            return _current[1]
    data = mb.Collaborations()
    data.artists = {m: dict(a) for m, a in base.artists.items()}
    data.pairs = dict(base.pairs)
    with _db() as conn:
        for line in _SCHEMA:
            conn.execute(line)
        artists = conn.execute("SELECT mbid, name, spotify FROM mb_artists").fetchall()
        pairs = conn.execute("SELECT a, b, song FROM mb_pairs").fetchall()
    for mbid, name, spotify in artists:
        mine = data.artists.setdefault(mbid, {"name": name, "spotify": [], "read": None})
        mine["spotify"] = list(dict.fromkeys(mine["spotify"] + json.loads(spotify)))
    for a, b, song in pairs:
        if a in data.artists and b in data.artists:
            data.pairs[(a, b)] = json.loads(song)
    with _lock:
        _current = (stamp, data)
    return data


def _fresh(at: Optional[float]) -> bool:
    return at is not None and time.time() - at < FRESH_SECONDS


def _is_full(mbid: str) -> bool:
    with _db() as conn:
        conn.execute(_SCHEMA[0])
        row = conn.execute("SELECT full_at FROM mb_artists WHERE mbid = ?", (mbid,)).fetchone()
    return bool(row) and _fresh(row[0])


def _is_guess(mbid: str) -> bool:
    with _db() as conn:
        conn.execute(_SCHEMA[0])
        row = conn.execute("SELECT guessed FROM mb_artists WHERE mbid = ?", (mbid,)).fetchone()
    return bool(row and row[0])


def _answered(a: str, b: str) -> Tuple[bool, bool]:
    """(whether they share a song, whether they share a collaborator): each True if that's been settled lately."""
    with _db() as conn:
        conn.execute(_SCHEMA[2])
        row = conn.execute("SELECT direct_at, shared_at FROM mb_checks WHERE a = ? AND b = ?", mb._pair(a, b)).fetchone()
    return (_fresh(row[0]), _fresh(row[1])) if row else (False, False)


def _mark(a: str, b: str, column: str) -> None:
    with _db() as conn:
        conn.execute(_SCHEMA[2])
        conn.execute(f"INSERT INTO mb_checks (a, b, {column}) VALUES (?, ?, ?) "
                     f"ON CONFLICT(a, b) DO UPDATE SET {column} = excluded.{column}", (*mb._pair(a, b), time.time()))


def _find(artist_id: str) -> Optional[str]:
    """The MusicBrainz artist we already know for a graph id."""
    artists = current().artists
    if mb.is_musicbrainz_id(artist_id):
        return artist_id[len(mb.PREFIX):]
    return next((m for m, a in artists.items() if artist_id in a["spotify"]), None)


def name_of(artist_id: str) -> str:
    return (current().artists.get(_find(artist_id) or "") or {"name": ""})["name"]


def graph_ids(artist_id: str) -> List[str]:
    """Every id the graph might use for a ``mb:`` artist."""
    artist = current().artists.get(artist_id[len(mb.PREFIX):]) or {"spotify": []}
    return [*artist["spotify"], artist_id]


# ----- checking -------------------------------------------------------------------
class Check:
    """One pair being checked. ``direct`` is set when the first question is answered, ``done`` at the end."""

    def __init__(self) -> None:
        self.direct, self.done = threading.Event(), threading.Event()


class Reader:
    def __init__(self, client: Optional[mb.Client] = None, name_of: Optional[Callable[[str], str]] = None):
        self._client = client or mb.Client(attempts=4)
        self._name_of = name_of
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="musicbrainz")
        self._running: Dict[Tuple[str, str], Check] = {}
        self._failed: Dict[Tuple[str, str], float] = {}
        self._unlisted: Dict[str, float] = {}  # ids MusicBrainz doesn't have
        self._guard = threading.Lock()

    def check(self, source_id: str, target_id: str) -> Optional[Check]:
        """Start checking a pair. None means there's nothing to wait for."""
        pair = mb._pair(source_id, target_id)
        now = time.time()
        with self._guard:
            if pair in self._running:
                return self._running[pair]
            if (len(self._running) >= MAX_WAITING or now - self._failed.get(pair, 0) < RETRY_SECONDS
                    or any(now - self._unlisted.get(i, 0) < 3600 for i in pair)):
                return None
            a, b = _find(source_id), _find(target_id)
            if source_id == target_id or (a and b and all(_answered(a, b))):
                return None
            check = self._running[pair] = Check()
        self._pool.submit(self._run, pair, check)
        return check

    def _run(self, pair: Tuple[str, str], check: Check) -> None:
        try:
            a, b = self._identify(pair[0]), self._identify(pair[1])
            if a and b:
                self._compare(a, b, check)
        except Exception as exc:  # busy or down: whatever was found is saved; try again later
            logger.warning(f"MusicBrainz check failed for {pair}: {exc}")
            self._failed[pair] = time.time()
        finally:
            with self._guard:
                self._running.pop(pair, None)
            check.direct.set()
            check.done.set()

    def _compare(self, a: str, b: str, check: Check) -> None:
        direct, shared = _answered(a, b)
        if not direct:
            self._songs(f"arid:{a} AND arid:{b}")
            _mark(a, b, "direct_at")
        check.direct.set()
        if shared or mb._pair(a, b) in current().pairs:
            return  # one song apart: who else they know doesn't matter
        if _is_full(a) or _is_full(b):
            small, other = (a, b) if _is_full(a) else (b, a)
        else:
            small, other = (a, b) if self._size(a) <= self._size(b) else (b, a)
            found, everything = self._songs(f"arid:{small}")
            if not everything:
                return
            if found:  # an artist with nothing listed may just not be filled in yet
                self._mark_full(small)
        people = sorted({y if x == small else x for x, y in current().pairs if small in (x, y)} - {other})
        for i in range(0, len(people), PEOPLE_PER_REQUEST):
            some = " OR ".join(f"arid:{p}" for p in people[i:i + PEOPLE_PER_REQUEST])
            if not self._songs(f"arid:{other} AND ({some})")[1]:
                return
        if _is_full(small):
            _mark(a, b, "shared_at")

    def _mark_full(self, mbid: str) -> None:
        known = current().artists[mbid]
        data = mb.Collaborations()
        data.artists[mbid] = {"name": known["name"], "spotify": known["spotify"], "read": None}
        _save(data, full=mbid)

    def _size(self, mbid: str) -> int:
        reply = self._client.fetch("recording", query=f"arid:{mbid} AND {RELEASED}", limit=1, offset=0) or {}
        return reply.get("count", 0)

    def _songs(self, who: str) -> Tuple[int, bool]:
        """Read and save every released song matching ``who``. Returns (how many, whether that's all of them).

        MusicBrainz can shuffle results between pages, repeating some songs and
        skipping others. So count the different songs received, and if any are
        missing read once more.
        """
        crawler = mb.Crawler(mb.Collaborations(), self._client, isrc_only=False)
        query = f"{who} AND {RELEASED}"
        seen: Set[str] = set()
        try:
            listed = self._pages(crawler, query, seen)
            if listed > SEARCH_LIMIT:
                budget = [MAX_SLICES]
                for first, last in ((1900, 1999), (2000, 2009), (2010, 2019), (2020, date.today().year + 1)):
                    self._years(crawler, query, seen, first, last, budget)
                if len(seen) < listed:
                    self._pages(crawler, f"{query} AND NOT firstreleasedate:[* TO *]", seen)
            elif len(seen) < listed:
                self._pages(crawler, query, seen)
        finally:
            if crawler.data.pairs:  # keep what we got, even if a later page failed
                _save(crawler.data)
        return listed, len(seen) >= listed

    def _pages(self, crawler: mb.Crawler, query: str, seen: Set[str]) -> int:
        """Read a search's pages into the crawler. Only the first if there are too many to finish. Returns the total."""
        count = 0
        for offset in range(0, SEARCH_LIMIT, mb.PAGE):
            reply = self._client.fetch("recording", query=query, limit=mb.PAGE, offset=offset) or {}
            count = reply.get("count", 0)
            for recording in reply.get("recordings", []):
                seen.add(recording["id"])
                crawler.add_song(recording)
            if offset + mb.PAGE >= count or count > SEARCH_LIMIT:
                break
        return count

    def _years(self, crawler: mb.Crawler, query: str, seen: Set[str], first: int, last: int, budget: List[int]) -> None:
        """Read songs first released in these years, halving the span until each part fits in one search."""
        if budget[0] <= 0:
            return
        budget[0] -= 1
        # From the day before, so songs dated with only a year are in range too.
        count = self._pages(crawler, f"{query} AND firstreleasedate:[{first - 1}-12-31 TO {last}-12-31]", seen)
        if count > SEARCH_LIMIT and first < last:
            middle = (first + last) // 2
            self._years(crawler, query, seen, first, middle, budget)
            self._years(crawler, query, seen, middle + 1, last, budget)

    # ----- who is who -----
    def _identify(self, artist_id: str) -> Optional[str]:
        """The MusicBrainz artist for a graph id: by their Spotify link, or an unmistakable name."""
        mbid = _find(artist_id)
        if mbid and mbid in current().artists:
            return mbid
        if mbid:
            artist = self._client.fetch(f"artist/{mbid}", inc="url-rels")
            return self._remember(mbid, artist["name"], mb.spotify_ids(artist)) if artist else self._unknown(artist_id)
        link = self._client.fetch("url", resource=f"https://open.spotify.com/artist/{artist_id}", inc="artist-rels")
        for relation in (link or {}).get("relations", []):
            if relation.get("artist") and not relation.get("ended"):
                return self._remember(relation["artist"]["id"], relation["artist"].get("name", ""), [artist_id])
        name = self._name_of(artist_id) if self._name_of else ""
        exact = self._named(name) if name else []
        linked = exact and (current().artists.get(exact[0]["id"]) or {"spotify": []})["spotify"]
        if len(exact) != 1 or linked:  # two people with one name, or it's someone else's page: don't guess
            return self._unknown(artist_id)
        return self._remember(exact[0]["id"], exact[0]["name"], [artist_id], guessed=True)

    def _remember(self, mbid: str, name: str, spotify: List[str], guessed: bool = False) -> str:
        data = mb.Collaborations()
        data.artists[mbid] = {"name": name, "spotify": spotify, "read": None}
        _save(data, guessed=guessed)
        return mbid

    def _unknown(self, artist_id: str) -> None:
        self._unlisted[artist_id] = time.time()

    def _named(self, name: str) -> List[Dict[str, Any]]:
        """Artists who go by a name now or are also known by it: Miley Cyrus is filed under "MILEY"."""
        safe = name.replace("\\", "").replace('"', "")
        reply = self._client.fetch("artist", query=f'artist:"{safe}" OR alias:"{safe}"', limit=10) or {}
        return [a for a in reply.get("artists", [])
                if mb.plain(name) in {mb.plain(n["name"]) for n in [a, *(a.get("aliases") or [])] if n.get("name")}]

    def find_by_name(self, name: str, seconds: float) -> Optional[str]:
        """The ``mb:`` id for an artist's name, preferring the one we have the most songs for."""
        data = current()
        ids = [m for m, a in data.artists.items() if mb.plain(a["name"]) == mb.plain(name)]
        if len(ids) == 1 and data.artists[ids[0]]["spotify"]:
            return mb.PREFIX + ids[0]
        try:
            found = {a["id"]: a for a in self._pool.submit(self._named, name).result(timeout=seconds)}
        except Exception:
            if not ids:
                raise
            found = {}  # MusicBrainz is busy, but we know someone with that name
        ids += [m for m in found if m not in ids]
        if not ids:
            return None
        degree = data.degrees()
        best = max(ids, key=lambda m: degree[m])  # the first of equals
        if best not in data.artists:
            self._remember(best, found[best]["name"], [])
        return mb.PREFIX + best

    def songs_with_names(self, artist_id: str, names: Iterable[str], seconds: float) -> None:
        """Look for an artist's songs with people we only know from Spotify, by name."""
        mbid = _find(artist_id)
        names = ['artistname:"' + n.replace("\\", "").replace('"', "") + '"' for n in names if n][:2 * PEOPLE_PER_REQUEST]
        if not mbid or not names or seconds <= 0:
            return

        def look() -> None:
            for i in range(0, len(names), PEOPLE_PER_REQUEST):
                self._songs(f"arid:{mbid} AND ({' OR '.join(names[i:i + PEOPLE_PER_REQUEST])})")

        try:
            self._pool.submit(look).result(timeout=seconds)
        except Exception as exc:
            logger.info(f"MusicBrainz name lookup unfinished: {exc!r}")

    def join_shared_names(self, ids: Iterable[str], seconds: float) -> bool:
        """Look up Spotify links for ``mb:`` artists, so a route can go through one known under two ids.

        For a middle artist whose song with one side came from Spotify and with
        the other from MusicBrainz. True if any link was found in time.
        """
        mbids = [i[len(mb.PREFIX):] for i in ids][:MAX_SHARED_NAMES]

        def look_up() -> bool:
            found = False
            for mbid in mbids:
                artist = self._client.fetch(f"artist/{mbid}", inc="url-rels")
                if artist and mb.spotify_ids(artist):
                    self._remember(mbid, artist["name"], mb.spotify_ids(artist))
                    found = True
            return found

        try:
            return bool(mbids) and self._pool.submit(look_up).result(timeout=max(0.0, seconds))
        except Exception as exc:  # slow or down: the answer just stays "best so far"
            logger.info(f"MusicBrainz link lookup unfinished: {exc!r}")
            return False

    # ----- how sure are we? -----
    def coverage(self, source: Dict[str, str], target: Dict[str, str], steps: int) -> Dict[str, Any]:
        """Whether an answer of ``steps`` songs (0: none found) is settled, and if not, why.

        One song: it exists, and nothing is shorter. Two: settled once we know
        they share no song. Three: once we know they share no collaborator
        either. Longer routes depend on everyone in between, so never.
        """
        a, b = _find(source["id"]), _find(target["id"])
        direct, shared = _answered(a, b) if a and b else (False, False)
        missing = [x.get("name") or "" for x in (source, target) if x["id"] in self._unlisted]
        guesses = [current().artists[m]["name"] for m in (a, b) if m and _is_guess(m)]
        if guesses and steps != 1:
            state, missing = "by_name", guesses
        elif steps == 1 or (steps == 2 and direct) or (steps == 3 and shared):
            state = "checked"
        elif shared:
            state = "beyond"  # not one or two songs; longer routes can't be settled
        elif missing:
            state = "not_listed"
        elif mb._pair(source["id"], target["id"]) in self._running:
            state = "checking"
        else:
            state = "failed"
        return {"checked": state == "checked", "state": state, "missing": missing}


_reader: Optional[Reader] = None


def start(name_of: Optional[Callable[[str], str]] = None) -> None:
    global _reader
    _reader = Reader(name_of=name_of)


def reader() -> Optional[Reader]:
    """The app's reader, or None when it's off (sample data, tests)."""
    return _reader
