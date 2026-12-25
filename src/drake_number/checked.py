"""Find routes for the two artists someone picked, from MusicBrainz, and say how sure an answer is.

A route of one or two songs depends only on the two chosen artists, so it can be
settled with a few requests:

1. Did they make a song together? One request asks for songs crediting both.
2. Does anyone have a song with each of them? Read the smaller of the two
   catalogs, then ask for the other artist's songs with any of those people.

If that isn't enough and they're far apart, or not connected yet, read further:
the other catalog, then the people around them.

Everything found is saved, along with the fact that a step was finished. That
turns an answer into "checked" or "best so far". "Checked" covers what
MusicBrainz lists. It can't promise a song MusicBrainz has never heard of.

MusicBrainz allows one request a second for the whole site. A few background
threads take turns, so a long check doesn't hold up someone else's search. A
search waits a while for its check; the check then carries on by itself.
"""
from __future__ import annotations

import json
import logging
import re
import threading
import time
from collections import OrderedDict
from datetime import date
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, List, Optional, Set, Tuple

from . import cache
from . import musicbrainz as mb
from .graph import ArtistGraph

logger = logging.getLogger(__name__)

FRESH_SECONDS = 14 * 24 * 60 * 60  # after this a check is done again
RETRY_SECONDS = 60  # how soon to try again after MusicBrainz was busy
MAX_WAITING = 20  # checks queued at once, so nobody can fill the queue
PEOPLE_PER_REQUEST = 40
WORKERS = 3
MAX_LOOKUPS = 6  # artist searches waiting at once; more than that only use what we know
WIDEN_PEOPLE = 12  # how many people's songs to read to connect two artists
SEARCH_LIMIT = 500  # MusicBrainz won't return more results than this for one search
MAX_SLICES = 40
RELEASED = "video:false AND (isrc:* OR status:official)"

_SCHEMA = (
    # What we learned about an artist. full_at: when their whole catalog was read, or null.
    # guessed: no longer set. 1 marks an old match by name alone, whose Spotify id isn't trusted.
    "CREATE TABLE IF NOT EXISTS mb_artists (mbid TEXT PRIMARY KEY, name TEXT, spotify TEXT, full_at REAL, guessed INTEGER)",
    "CREATE TABLE IF NOT EXISTS mb_pairs (a TEXT, b TEXT, song TEXT, PRIMARY KEY (a, b))",
    # When each question about two artists was answered, or null.
    "CREATE TABLE IF NOT EXISTS mb_checks (a TEXT, b TEXT, direct_at REAL, shared_at REAL, PRIMARY KEY (a, b))",
)

_lock = threading.Lock()
_version = 0  # goes up when anything is saved
_current: Tuple[Any, Optional[mb.Collaborations]] = (None, None)
_graph: Tuple[Any, Any] = (None, None)
_index: Tuple[Any, List[Tuple[str, str, int]]] = (None, [])


# ----- what we know -------------------------------------------------------------
def _db():
    return cache._connect()


def _save(data: mb.Collaborations, full: Optional[str] = None) -> None:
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
                "guessed = 0",
                (mbid, a["name"], json.dumps(list(dict.fromkeys(old["spotify"] + a["spotify"]))),
                 time.time() if mbid == full else None, 0))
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
        artists = conn.execute("SELECT mbid, name, spotify, guessed FROM mb_artists").fetchall()
        pairs = conn.execute("SELECT a, b, song FROM mb_pairs").fetchall()
    for mbid, name, spotify, guessed in artists:
        mine = data.artists.setdefault(mbid, {"name": name, "spotify": [], "read": None})
        if not guessed:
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


def version() -> int:
    """Changes whenever something new is found."""
    return _version


def saved_artists() -> int:
    """How many artists searches have found, apart from the data that ships with the app."""
    with _db() as conn:
        conn.execute(_SCHEMA[0])
        return conn.execute("SELECT COUNT(*) FROM mb_artists").fetchone()[0]


def graph_id(mbid: str) -> str:
    """The id the graph uses for an artist: the Spotify id MusicBrainz lists, so old links work, or ``mb:<mbid>``."""
    spotify = (current().artists.get(mbid) or {"spotify": []})["spotify"]
    return spotify[0] if spotify else mb.PREFIX + mbid


def known(artist_id: str) -> Optional[Dict[str, str]]:
    """{"id", "name"} for any id of an artist we have, else None."""
    mbid = _find(artist_id)
    artist = current().artists.get(mbid or "")
    return {"id": graph_id(mbid), "name": artist["name"]} if artist else None


def graph() -> ArtistGraph:
    """Every collaboration we know, rebuilt only when something new is found."""
    global _graph
    data = current()
    with _lock:
        if _graph[0] is data:
            return _graph[1]
    built = ArtistGraph.from_neighbor_maps(data.neighbor_maps())
    with _lock:
        _graph = (data, built)
    return built


# ----- checking -------------------------------------------------------------------
class Check:
    """One pair being checked. ``direct`` is set when the first question is answered, ``done`` at the end."""

    def __init__(self) -> None:
        self.direct, self.done = threading.Event(), threading.Event()


class Reader:
    def __init__(self, client: Optional[mb.Client] = None):
        self._client = client or mb.Client(attempts=4)
        self._pool = ThreadPoolExecutor(max_workers=WORKERS, thread_name_prefix="musicbrainz")
        self._lookups = ThreadPoolExecutor(max_workers=2, thread_name_prefix="musicbrainz-search")
        self._looking = 0
        self._found: "OrderedDict[str, Tuple[float, List[Dict[str, Any]]]]" = OrderedDict()  # recent artist searches
        self._names: Dict[str, str] = {}  # names of artists found by those searches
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
        if shared or a == b or mb._pair(a, b) in current().pairs:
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
        settled = _is_full(small)
        self._widen(small, other)
        if settled:
            _mark(a, b, "shared_at")

    def _distance(self, a: str, b: str) -> Optional[int]:
        return graph().bfs_from(graph_id(b)).distance(graph_id(a))

    def _widen(self, small: str, other: str) -> None:
        """Read further when two artists are far apart, or not connected by anything we know."""
        steps = self._distance(small, other)
        if steps is not None and steps <= 3:
            return
        if not _is_full(other) and self._songs(f"arid:{other}")[1]:
            self._mark_full(other)
        if self._distance(small, other) is not None:
            return
        # Someone new and their collaborators: read outward from both until they meet.
        seen, frontier = {small, other}, [small, other]
        for _ in range(WIDEN_PEOPLE):
            pairs, degree = current().pairs, current().degrees()
            around = {y if x in frontier else x for x, y in pairs if (x in frontier) != (y in frontier)} - seen
            if not around:
                return
            person = max(around, key=lambda m: (degree[m], m))
            seen.add(person)
            frontier.append(person)
            self._songs(f"arid:{person}")
            if self._distance(small, other) is not None:
                return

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
        """The MusicBrainz artist for an id. Spotify ids work if MusicBrainz lists that Spotify page."""
        mbid = _find(artist_id)
        if mbid and mbid in current().artists:
            return mbid
        if mbid:
            name = self._names.get(mbid)
            if name:
                return self._remember(mbid, name, [])
            artist = self._client.fetch(f"artist/{mbid}", inc="url-rels")
            return self._remember(mbid, artist["name"], mb.spotify_ids(artist)) if artist else self._unknown(artist_id)
        link = self._client.fetch("url", resource=f"https://open.spotify.com/artist/{artist_id}", inc="artist-rels")
        for relation in (link or {}).get("relations", []):
            if relation.get("artist") and not relation.get("ended"):
                return self._remember(relation["artist"]["id"], relation["artist"].get("name", ""), [artist_id])
        return self._unknown(artist_id)

    def _remember(self, mbid: str, name: str, spotify: List[str]) -> str:
        data = mb.Collaborations()
        data.artists[mbid] = {"name": name, "spotify": spotify, "read": None}
        _save(data)
        return mbid

    def _unknown(self, artist_id: str) -> None:
        self._unlisted[artist_id] = time.time()

    def artist(self, artist_id: str, seconds: float) -> Optional[Dict[str, str]]:
        """{"id", "name"} for an id, asking MusicBrainz if it's new. None if it has no such artist.

        Raises if MusicBrainz is too slow or down.
        """
        found = known(artist_id)
        if found or time.time() - self._unlisted.get(artist_id, 0) < 3600:
            return found
        self._lookups.submit(self._identify, artist_id).result(timeout=seconds)
        return known(artist_id)

    def _look_up(self, name: str) -> List[Dict[str, Any]]:
        """Artists MusicBrainz finds for a name, best first. Remembered for a day."""
        key = mb.plain(name)
        at, artists = self._found.get(key, (0.0, []))
        if time.time() - at < 24 * 3600:
            return artists
        safe = re.sub(r'[\\"]', "", name)
        reply = self._client.fetch("artist", query=f'artist:"{safe}" OR alias:"{safe}"', limit=10) or {}
        artists = [a for a in reply.get("artists", []) if a.get("id") and a.get("name") and not a["name"].startswith("[")]
        for a in artists:
            self._names[a["id"]] = a["name"]
        self._found[key] = (time.time(), artists)
        while len(self._found) > 2000:
            self._found.popitem(last=False)
        return artists

    def _named(self, name: str) -> List[Dict[str, Any]]:
        """Artists who go by a name now or are also known by it: Miley Cyrus is filed under "MILEY"."""
        return [a for a in self._look_up(name)
                if mb.plain(name) in {mb.plain(n["name"]) for n in [a, *(a.get("aliases") or [])] if n.get("name")}]

    def find_by_name(self, name: str, seconds: float) -> Optional[str]:
        """The id for an artist's name, preferring the one we have the most songs for."""
        data = current()
        ids = [m for m, a in data.artists.items() if mb.plain(a["name"]) == mb.plain(name)]
        if len(ids) == 1 and data.artists[ids[0]]["spotify"]:
            return graph_id(ids[0])
        try:
            found = {a["id"]: a for a in self._lookups.submit(self._named, name).result(timeout=seconds)}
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
        return graph_id(best)

    def search(self, text: str, limit: int, seconds: float) -> List[Dict[str, Any]]:
        """Artists matching what someone has typed so far: those we know, then MusicBrainz's own search.

        MusicBrainz is only asked when nobody we know has exactly that name, and
        if it's slow the ones we know are still returned.
        """
        ours = search_known(text, limit)
        exact = any(mb.plain(a["name"]) == mb.plain(text) for a in ours)
        if exact or len(mb.plain(text)) < 3 or len(ours) >= limit or self._looking >= MAX_LOOKUPS:
            return ours
        self._looking += 1
        job = self._lookups.submit(self._look_up, text)
        job.add_done_callback(lambda _: setattr(self, "_looking", self._looking - 1))
        try:
            found = job.result(timeout=min(seconds, 1.5) if ours else seconds)
        except Exception as exc:
            logger.info(f"MusicBrainz artist search unfinished: {exc!r}")
            return ours
        have = {a["mbid"] for a in ours}
        theirs = [{"id": graph_id(a["id"]), "mbid": a["id"], "name": a["name"], "note": a.get("disambiguation") or ""}
                  for a in found if a["id"] not in have]
        same = [a for a in theirs if mb.plain(a["name"]) == mb.plain(text)]
        return (same + ours + [a for a in theirs if a not in same])[:limit]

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
        if steps == 1 or (steps == 2 and direct) or (steps == 3 and shared):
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


def search_known(text: str, limit: int) -> List[Dict[str, Any]]:
    """Artists we have whose name, or a word in it, starts with ``text``. Exact names first, then the best connected."""
    global _index
    data = current()
    with _lock:
        fresh, index = _index[0] is data, _index[1]
    if not fresh:
        degree = data.degrees()
        index = [(mb.plain(a["name"]), m, degree[m]) for m, a in data.artists.items()]
        with _lock:
            _index = (data, index)
    wanted = mb.plain(text)
    word = re.compile(r"\b" + re.escape(text.strip().casefold()))
    hits = []
    for name, mbid, degree in index:
        if name.startswith(wanted):
            hits.append((name != wanted, 0, -degree, name, mbid))
        elif len(wanted) > 2 and word.search(data.artists[mbid]["name"].casefold()):
            hits.append((True, 1, -degree, name, mbid))
    return [{"id": graph_id(m), "mbid": m, "name": data.artists[m]["name"], "note": ""} for *_, m in sorted(hits)[:limit]]


_reader: Optional[Reader] = None


def start() -> None:
    global _reader
    _reader = Reader()


def reader() -> Optional[Reader]:
    """The app's reader, or None when it's off (sample data, tests)."""
    return _reader
