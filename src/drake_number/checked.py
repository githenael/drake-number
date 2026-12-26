"""What the site knows, how it learns more, and how sure an answer is.

Almost every answer comes straight from memory (``world.py``): the site holds
every collaboration in MusicBrainz's latest export, and downloads a newer one
by itself. A route found there is the shortest there is, as of that export.

MusicBrainz itself is only asked about what the export can't know:

* songs that came out since, by the two artists someone picked;
* an artist who isn't in it, whose songs are then read.

Everything found is saved and added to what's in memory. MusicBrainz allows one
request a second for the whole site and is often busy, so nobody waits for this
if there's already a route to show, and one failed request never ends a check:
it moves on to the next step.

Until the export has been downloaded, the small data file that ships with the
app stands in, and answers are checked by asking MusicBrainz about both artists.
"""
from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
import zipfile
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from . import cache
from . import musicbrainz as mb
from .world import World

logger = logging.getLogger(__name__)

FRESH_SECONDS = 14 * 24 * 60 * 60  # after this a check is done again
NEWS_SECONDS = 24 * 60 * 60  # how often to ask what an artist has released since the export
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
_full: Optional[World] = None  # the full export, once loaded
_world: Tuple[Any, Optional[World]] = (None, None)  # (what it was built from, the world)


# ----- what we know -------------------------------------------------------------
def _db():
    return cache._connect()


def world() -> World:
    """Everything we know."""
    global _world
    with _lock:
        built_from = (cache._db_path(), _full or mb.shipped())
        if _world[0] == built_from and _world[1] is not None:
            return _world[1]
        w = _full or World.from_collaborations(mb.shipped())
        with _db() as conn:
            for line in _SCHEMA:
                conn.execute(line)
            artists = conn.execute("SELECT mbid, name, spotify, guessed FROM mb_artists").fetchall()
            pairs = conn.execute("SELECT a, b, song FROM mb_pairs").fetchall()
        for mbid, name, spotify, guessed in artists:
            w.add_artist(mbid, name, [] if guessed else json.loads(spotify))
        exported = w.about["exported"][:10] if w.complete else ""
        for a, b, song in pairs:
            found = json.loads(song)
            both = [w.index(mb.PREFIX + m) for m in (a, b)]
            if exported and "" < found.get("date", "") < exported and all(i is not None and w.in_base(i) for i in both):
                continue  # out before the export, so the export knows better: it leaves out mashups
            w.add_pair(a, b, found)
        _world = (built_from, w)
        return w


def _save(data: mb.Collaborations, full: Optional[str] = None) -> None:
    """Add artists and songs to what we know. ``full``: an artist whose whole catalog this is."""
    w = world()
    with _db() as conn:
        for line in _SCHEMA:
            conn.execute(line)
        for mbid, a in data.artists.items():
            conn.execute(
                "INSERT INTO mb_artists VALUES (?, ?, ?, ?, 0) ON CONFLICT(mbid) DO UPDATE SET name = excluded.name, "
                "spotify = CASE WHEN excluded.spotify = '[]' AND NOT guessed THEN spotify ELSE excluded.spotify END, "
                "full_at = COALESCE(excluded.full_at, full_at), guessed = 0",
                (mbid, a["name"], json.dumps(a["spotify"]), time.time() if mbid == full else None))
        with _lock:
            for mbid, a in data.artists.items():
                w.add_artist(mbid, a["name"], a["spotify"])
            for (a, b), song in data.pairs.items():
                if w.add_pair(a, b, song):
                    conn.execute("INSERT OR REPLACE INTO mb_pairs VALUES (?, ?, ?)",
                                 (a, b, json.dumps(song, ensure_ascii=False)))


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


def saved_artists() -> int:
    """How many artists searches have found, apart from the data we start with."""
    with _db() as conn:
        conn.execute(_SCHEMA[0])
        return conn.execute("SELECT COUNT(*) FROM mb_artists").fetchone()[0]


def known(artist_id: str) -> Optional[Dict[str, str]]:
    """{"id", "name"} for any id of an artist we have, else None."""
    w = world()
    i = w.index(artist_id)
    return None if i is None else {"id": w.id(i), "name": w.name(i)}


def _mbid(artist_id: str) -> Optional[str]:
    found = known(artist_id)
    return found["id"][len(mb.PREFIX):] if found else None


def _steps(a: str, b: str) -> Optional[int]:
    w = world()
    i, j = w.index(mb.PREFIX + a), w.index(mb.PREFIX + b)
    found = None if i is None or j is None else w.routes(i, j)
    return len(found.levels) if found else None


def _read_in_full(artist_id: str) -> bool:
    """Whether we have every song of theirs that MusicBrainz listed at the time of the export, or later."""
    w = world()
    i = w.index(artist_id)
    return i is not None and w.complete and (w.in_base(i) or _is_full(w.id(i)[len(mb.PREFIX):]))


# ----- the full export ---------------------------------------------------------
FULL_DATA_URL = "https://github.com/githenael/drake-number/releases/download/collaborations/collaborations.zip"
LOOK_AGAIN_SECONDS = 10 * 60  # asks only whether the file changed, so it costs next to nothing
RETRY_DOWNLOAD_SECONDS = 5 * 60


FULL_DATA_MB = 450  # the whole app with the export in memory, with some room
SWAP_MB = 700  # and while a newer export replaces it


def memory_limit_mb() -> float:
    """How much memory this container may use."""
    for limit in ("/sys/fs/cgroup/memory.max", "/sys/fs/cgroup/memory/memory.limit_in_bytes"):
        try:
            return int(Path(limit).read_text()) / 1024 ** 2
        except (OSError, ValueError):  # not there, or "max"
            continue
    return float("inf")


def full_data_path() -> Path:
    return Path(os.getenv("FULL_DATA_PATH") or Path(cache._db_path()).parent / "collaborations.zip")


def use_full_data(loaded: World) -> None:
    global _full
    with _lock:
        _full = loaded
    world()  # add what searches have found, before anyone needs it
    logger.info(f"loaded the full export of {loaded.about.get('exported')}: "
                f"{loaded.about['artists']:,} artists, {loaded.about['pairs']:,} pairs")


def download_full_data(url: str, path: Path, load: bool = True) -> Optional[World]:
    """Fetch the export if there's a newer one, and load it."""
    import requests

    mark = path.with_suffix(".etag")
    have = mark.read_text() if mark.exists() and path.exists() else ""
    part = path.with_suffix(".part")
    with requests.get(url, stream=True, timeout=60, headers={"If-None-Match": have} if have else {}) as reply:
        etag = reply.headers.get("ETag", "")
        if reply.status_code == 304 or (have and etag == have):
            return None
        reply.raise_for_status()
        with open(part, "wb") as f:
            for piece in reply.iter_content(1 << 20):
                f.write(piece)
    # A broken download must not replace a good file
    loaded = World.from_file(part) if load else None
    with zipfile.ZipFile(part) as z:
        if z.testzip():
            raise zipfile.BadZipFile(f"damaged download: {part}")
    os.replace(part, path)
    mark.write_text(etag)
    return loaded


def _keep_up_to_date(url: str, path: Path) -> None:
    while True:
        try:
            room = _full is None or memory_limit_mb() >= SWAP_MB  # for two at once; if not, the next restart loads it
            newer = download_full_data(url, path, load=room)
            if newer:
                use_full_data(newer)
            del newer  # so an older export isn't kept in memory between looks
            pause = LOOK_AGAIN_SECONDS
        except Exception as exc:  # not published yet, or offline: carry on with what we have
            logger.warning(f"full export not downloaded: {exc}")
            pause = LOOK_AGAIN_SECONDS if _full else RETRY_DOWNLOAD_SECONDS
        time.sleep(pause)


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
        self._news: Dict[str, float] = {}  # artist id -> when we last asked for their new songs
        self._guard = threading.Lock()
        self._trouble: Set[int] = set()  # threads whose current check hit a problem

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
            if source_id == target_id or not self._work(source_id, target_id):
                return None
            check = self._running[pair] = Check()
        self._pool.submit(self._run, pair, check)
        return check

    def _work(self, a: str, b: str) -> bool:
        """Whether there's anything worth asking MusicBrainz."""
        if _read_in_full(a) and _read_in_full(b):
            return any(time.time() - self._news.get(i, 0) > NEWS_SECONDS for i in (a, b))
        a, b = _mbid(a), _mbid(b)
        return not (a and b and all(_answered(a, b)))

    def _run(self, pair: Tuple[str, str], check: Check) -> None:
        try:
            a, b = self._identify(pair[0]), self._identify(pair[1])
            if a and b:
                self._compare(a, b, check)
                if threading.get_ident() in self._trouble:
                    self._failed[pair] = time.time()
        except Exception as exc:  # busy or down: whatever was found is saved; try again later
            logger.warning(f"MusicBrainz check failed for {pair}: {exc}")
            self._failed[pair] = time.time()
        finally:
            with self._guard:
                self._running.pop(pair, None)
            check.direct.set()
            check.done.set()

    def _try(self, step: Callable[..., Any], *args: Any) -> Any:
        """Do one step. If MusicBrainz is busy, note it and carry on with the next."""
        try:
            return step(*args)
        except Exception as exc:
            logger.warning(f"MusicBrainz step failed, moving on: {exc}")
            self._trouble.add(threading.get_ident())
            return None

    def _compare(self, a: str, b: str, check: Check) -> None:
        self._trouble.discard(threading.get_ident())
        ids = [mb.PREFIX + a, mb.PREFIX + b]
        if all(map(_read_in_full, ids)):
            check.direct.set()
            for artist_id in ids:
                self._try(self._read_news, artist_id)
        elif world().complete:
            for artist_id in ids:
                if not _read_in_full(artist_id):
                    self._try(self._read_all, artist_id[len(mb.PREFIX):])
                check.direct.set()
            self._widen(a, b)
        else:
            self._compare_without_export(a, b, check)

    def _read_news(self, artist_id: str) -> None:
        """Songs an artist has released since the export, and a month before, for late entries."""
        if time.time() - self._news.get(artist_id, 0) < NEWS_SECONDS:
            return
        try:
            since = date.fromisoformat(world().about.get("exported", "")[:10]) - timedelta(days=30)
        except ValueError:
            since = date.today() - timedelta(days=60)
        self._songs(f"arid:{artist_id[len(mb.PREFIX):]} AND firstreleasedate:[{since} TO {date.today() + timedelta(days=30)}]")
        self._news[artist_id] = time.time()

    def _read_all(self, mbid: str) -> None:
        found, everything = self._songs(f"arid:{mbid}")
        if found and everything:  # an artist with nothing listed may just not be filled in yet
            self._mark_full(mbid)

    def _compare_without_export(self, a: str, b: str, check: Check) -> None:
        """Settle one or two songs by asking about these two artists.

        Did they make a song together? One request. Does anyone have a song with
        each of them? Read the smaller catalog, then ask for the other artist's
        songs with any of those people.
        """
        direct, shared = _answered(a, b)
        if not direct and self._try(self._songs, f"arid:{a} AND arid:{b}"):
            _mark(a, b, "direct_at")
        check.direct.set()
        if shared or _steps(a, b) == 1:
            return
        sizes = [0 if _is_full(m) else self._try(self._size, m) for m in (a, b)]
        small, other = (a, b) if (sizes[0] or 0) <= (sizes[1] or 0) else (b, a)
        if not _is_full(small):
            self._try(self._read_all, small)
        people = sorted(set(self._people(small)) - {other})
        asked = [self._try(self._songs, f"arid:{other} AND ({' OR '.join('arid:' + p for p in some)})")
                 for some in (people[i:i + PEOPLE_PER_REQUEST] for i in range(0, len(people), PEOPLE_PER_REQUEST))]
        settled = _is_full(small) and all(reply and reply[1] for reply in asked)
        self._widen(small, other)
        if settled:
            _mark(a, b, "shared_at")

    def _people(self, mbid: str) -> List[str]:
        w = world()
        i = w.index(mb.PREFIX + mbid)
        return [] if i is None else [w.id(j)[len(mb.PREFIX):] for j in w._around(i)]

    def _widen(self, a: str, b: str) -> None:
        """Read further when two artists are far apart, or not connected by anything we know."""
        steps = _steps(a, b)
        if steps is not None and (steps <= 3 or world().complete):
            return
        for m in (a, b):
            if not _is_full(m):
                self._try(self._read_all, m)
        # Read the people around them, best connected first, until the two meet.
        w = world()
        seen, reached = {a, b}, [a, b]
        for _ in range(WIDEN_PEOPLE):
            if _steps(a, b) is not None:
                return
            around = {p for m in reached for p in self._people(m)} - seen
            if not around:
                return
            person = max(around, key=lambda m: (w.known(w.index(mb.PREFIX + m)), m))
            seen.add(person)
            reached.append(person)
            self._try(self._songs, f"arid:{person}")

    def _mark_full(self, mbid: str) -> None:
        data = mb.Collaborations()
        data.artists[mbid] = {"name": known(mb.PREFIX + mbid)["name"], "spotify": [], "read": None}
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
        mbid = _mbid(artist_id)
        if mbid:
            return mbid
        if mb.is_musicbrainz_id(artist_id):
            mbid = artist_id[len(mb.PREFIX):]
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

    def find_by_name(self, name: str, seconds: float, guess: bool = False) -> Optional[str]:
        """The id for an artist's name: the best known artist who goes by it.

        ``guess``: if nobody does, take who the search box would list first, as
        when someone types "raven lenae" and doesn't pick from the list.
        """
        w = world()
        ours = w.find_exact(name)
        if guess and w.complete:
            ours = ours or w.find(name, 1)
        if ours and w.complete:
            return w.id(ours[0])
        try:
            found = self._lookups.submit(self._named, name).result(timeout=seconds)
        except Exception:
            if not ours:
                raise
            found = []  # MusicBrainz is busy, but we know someone with that name
        for a in found:
            i = w.index(mb.PREFIX + a["id"])
            if i is not None and i not in ours:
                ours.append(i)
        if ours:
            return w.id(max(ours, key=lambda i: (w.known(i), -i)))
        return mb.PREFIX + self._remember(found[0]["id"], found[0]["name"], []) if found else None

    def search(self, text: str, limit: int, seconds: float) -> List[Dict[str, Any]]:
        """Artists matching what someone has typed so far: those we know, then MusicBrainz's own search.

        MusicBrainz is only asked when nobody we know goes by exactly that name,
        and if it's slow the ones we know are still returned.
        """
        ours = search_known(text, limit)
        if len(mb.plain(text)) < 3 or len(ours) >= limit or self._looking >= MAX_LOOKUPS or world().find_exact(text):
            return ours
        self._looking += 1
        job = self._lookups.submit(self._look_up, text)
        job.add_done_callback(lambda _: setattr(self, "_looking", self._looking - 1))
        try:
            found = job.result(timeout=min(seconds, 1.5) if ours else seconds)
        except Exception as exc:
            logger.info(f"MusicBrainz artist search unfinished: {exc!r}")
            return ours
        have = {a["id"] for a in ours}
        theirs = [{"id": mb.PREFIX + a["id"], "name": a["name"], "note": a.get("disambiguation") or ""} for a in found]
        theirs = [a for a in theirs if a["id"] not in have]
        same = [a for a in theirs if mb.plain(a["name"]) == mb.plain(text)]
        return (same + ours + [a for a in theirs if a not in same])[:limit]

    # ----- how sure are we? -----
    def coverage(self, source: Dict[str, str], target: Dict[str, str], steps: int) -> Dict[str, Any]:
        """Whether an answer of ``steps`` songs (0: none found) is settled, and if not, why.

        With the full export, any answer about two artists in it is settled: the
        shortest route through every song MusicBrainz listed that day.

        Without it: one song exists, and nothing is shorter. Two is settled once
        we know they share no song, and three once we know they share no
        collaborator either. Longer routes depend on everyone in between.
        """
        out = {"missing": [], "as_of": ""}
        if steps == 1:
            return {**out, "checked": True, "state": "checked"}
        if _read_in_full(source["id"]) and _read_in_full(target["id"]):
            return {**out, "checked": True, "state": "checked", "as_of": world().about.get("exported", "")[:10]}
        a, b = _mbid(source["id"]), _mbid(target["id"])
        direct, shared = _answered(a, b) if a and b else (False, False)
        missing = [x.get("name") or "" for x in (source, target) if x["id"] in self._unlisted]
        if (steps == 2 and direct) or (steps == 3 and shared):
            state = "checked"
        elif mb._pair(source["id"], target["id"]) in self._running:
            state = "checking"
        elif shared:
            state = "beyond"  # not one or two songs; longer routes can't be settled
        elif missing:
            state = "not_listed"
        else:
            state = "failed"
        return {**out, "checked": state == "checked", "state": state, "missing": missing}


def search_known(text: str, limit: int) -> List[Dict[str, Any]]:
    """Artists we have that match what someone has typed so far."""
    w = world()
    return [{"id": w.id(i), "name": w.name(i), "note": w.note(i)} for i in w.find(text, limit)]


_reader: Optional[Reader] = None


def start(url: Optional[str] = None) -> None:
    """Load the export if we have it, and keep it up to date in the background."""
    global _reader
    _reader = Reader()
    if memory_limit_mb() < FULL_DATA_MB:
        logger.error(f"only {memory_limit_mb():.0f} MB of memory: using the small data file, not the full export")
        return
    path = full_data_path()
    if path.exists():
        try:
            use_full_data(World.from_file(path))
        except Exception as exc:
            logger.warning(f"could not read {path}, will download it again: {exc}")
            path.unlink()
    url = url or os.getenv("FULL_DATA_URL", FULL_DATA_URL)
    if url != "off":
        threading.Thread(target=_keep_up_to_date, args=(url, path), daemon=True, name="full-export").start()


def reader() -> Optional[Reader]:
    """The app's reader, or None when it's off (sample data, tests)."""
    return _reader
