"""Collaborations from MusicBrainz, an open music database.

Two halves:

* ``Collaborations`` reads the data file that ships with the app and hands it to
  the graph. No network.
* ``Crawler`` builds that file. It starts from a list of well-known artists,
  reads each one's recordings, and moves outward through whoever they share
  songs with, best-connected artists first. Run it with
  ``python -m drake_number.musicbrainz``. It can stop at any point and pick up
  where it left off, because the data file is its only state.

MusicBrainz asks for at most one request a second and a User-Agent that says who
is calling. Its core data (artists, recordings, credits) is CC0.
"""
from __future__ import annotations

import argparse
import json
import re
import time
import unicodedata
from bisect import bisect_left, bisect_right
from collections import Counter
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Set, Tuple

DATA_FILE = Path(__file__).parent / "data" / "musicbrainz.json"
SEED_FILE = Path(__file__).parent / "data" / "musicbrainz_seeds.txt"
API = "https://musicbrainz.org/ws/2"
USER_AGENT = "SixDegreesOfDrake/0.1 (https://github.com/githenael/drake-number)"

PREFIX = "mb:"  # marks MusicBrainz ids, so they are never sent to Spotify
MAX_ARTISTS_ON_SONG = 10  # more than this is usually a compilation or charity single
PAGE = 100
VARIOUS_ARTISTS = "89ad4ac3-39f7-470e-963a-56509c546377"
_ALTERNATE = re.compile(
    r"\b(remix|mix|live|instrumental|acapella|a cappella|karaoke|edit|version|demo|sped up|slowed|mashup)\b", re.I
)


def is_musicbrainz_id(value: Optional[str]) -> bool:
    return bool(value) and value.startswith(PREFIX)


# ----- the data file ----------------------------------------------------------
class Collaborations:
    """Artists, and one song for each pair of artists who made one together."""

    def __init__(self) -> None:
        # mbid -> {"name", "spotify": [ids], "read": date its recordings were read, or None}
        self.artists: Dict[str, Dict[str, Any]] = {}
        # (mbid, mbid), sorted -> {"song", "recording", "artists": count, "date"}
        self.pairs: Dict[Tuple[str, str], Dict[str, Any]] = {}

    @classmethod
    def load(cls, path: Path) -> "Collaborations":
        data = cls()
        if not path.exists():
            return data
        raw = json.loads(path.read_text(encoding="utf-8"))
        for mbid, name, spotify, read in raw["artists"]:
            data.artists[mbid] = {"name": name, "spotify": spotify, "read": read}
        ids = list(data.artists)
        for a, b, song, recording, count, released in raw["pairs"]:
            data.pairs[_pair(ids[a], ids[b])] = {
                "song": song, "recording": recording, "artists": count, "date": released,
            }
        return data

    def save(self, path: Path) -> None:
        """One artist or pair per line, in a fixed order, so changes are easy to review."""
        ids = sorted(self.artists)
        position = {mbid: i for i, mbid in enumerate(ids)}

        def dump(rows: Iterable[list]) -> str:
            return ",\n".join(json.dumps(r, ensure_ascii=False, separators=(",", ":")) for r in rows)

        artists = dump([m, a["name"], a["spotify"], a["read"]] for m, a in ((m, self.artists[m]) for m in ids))
        pairs = dump(
            [position[a], position[b], p["song"], p["recording"], p["artists"], p["date"]]
            for (a, b), p in sorted(self.pairs.items())
        )
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_suffix(".tmp")
        temp.write_text(
            '{"source":"MusicBrainz (CC0)",\n"artists":[\n' + artists + '\n],\n"pairs":[\n' + pairs + "\n]}\n",
            encoding="utf-8",
        )
        temp.replace(path)  # a crash part-way through can't leave a broken file

    def degrees(self) -> Counter:
        count: Counter = Counter()
        for a, b in self.pairs:
            count[a] += 1
            count[b] += 1
        return count

    def neighbor_maps(self, known_ids: Iterable[str] = (), same: Optional[Dict[str, str]] = None) -> Dict[str, Dict[str, Dict[str, Any]]]:
        """The same shape the Spotify cache uses, so both can go into one graph.

        Artists are keyed by Spotify id when we know it. Some have several; one
        that is already in ``known_ids`` wins, so the two sources line up.
        ``same`` gives ids for artists MusicBrainz has no Spotify link for.
        """
        known = set(known_ids)
        same = same or {}

        def node(mbid: str) -> str:
            spotify = self.artists[mbid]["spotify"]
            return next((s for s in spotify if s in known),
                        spotify[0] if spotify else same.get(mbid, PREFIX + mbid))

        key = {mbid: node(mbid) for mbid in self.artists}
        maps: Dict[str, Dict[str, Dict[str, Any]]] = {}
        for (a, b), p in self.pairs.items():
            for x, y in ((a, b), (b, a)):
                maps.setdefault(key[x], {})[key[y]] = {
                    "track_id": PREFIX + p["recording"],
                    "track_name": p["song"],
                    "neighbor_name": self.artists[y]["name"],
                }
        return maps

    def well_known(self, names: Optional[Iterable[str]] = None) -> Set[str]:
        """Graph ids of the artists on the seed list whose own catalog has been read.

        Being well connected isn't the same as being famous: past the seed list,
        the importer reads producers and features that few players would know.
        """
        wanted = {plain(n) for n in (seed_names() if names is None else names)}
        degree = self.degrees()
        best: Dict[str, str] = {}  # two artists can share a name; keep the better connected
        for mbid, artist in self.artists.items():
            name = plain(artist["name"])
            if artist["read"] and name in wanted and (name not in best or degree[mbid] > degree[best[name]]):
                best[name] = mbid
        return {(self.artists[m]["spotify"] or [PREFIX + m])[0] for m in best.values()}

    def song_popularity(self) -> Dict[str, int]:
        """0-100 for each song, from how connected its less-connected artist is.

        MusicBrainz has no play counts. This keeps the game's idea that a deeper
        cut scores more, without using any Spotify data.
        """
        degree = self.degrees()
        least: Dict[str, int] = {}
        for (a, b), p in self.pairs.items():
            track = PREFIX + p["recording"]
            least[track] = max(least.get(track, 0), min(degree[a], degree[b]))
        # Rank songs against each other, so scores spread evenly from 0 to 100.
        ranked = sorted(least.values())
        return {
            track: round(50 * (bisect_left(ranked, n) + bisect_right(ranked, n)) / len(ranked))
            for track, n in least.items()
        }


def plain(name: str) -> str:
    """A name without case, accents, spaces or punctuation: MusicBrainz writes JAY-Z as "JAŸ‐Z"."""
    letters = "".join(c for c in unicodedata.normalize("NFKD", name.casefold()) if not unicodedata.combining(c))
    return re.sub(r"[\W_]+", "", letters) or name


def seed_names(path: Path = SEED_FILE) -> List[str]:
    lines = path.read_text(encoding="utf-8").splitlines()
    return [name for name in (line.split("#")[0].strip() for line in lines) if name]


def _pair(a: str, b: str) -> Tuple[str, str]:
    return (a, b) if a < b else (b, a)


@lru_cache(maxsize=1)
def shipped() -> Collaborations:
    """The data file that ships with the app (empty if there isn't one)."""
    return Collaborations.load(DATA_FILE)


def add_to(neighbor_maps: Dict[str, Dict[str, Any]], data: Optional[Collaborations] = None) -> Dict[str, Dict[str, Any]]:
    """Add MusicBrainz collaborations to maps from the cache, which keep priority."""
    data = shipped() if data is None else data
    known = set(neighbor_maps)
    for neighbors in neighbor_maps.values():
        known.update(neighbors)
    for artist, neighbors in data.neighbor_maps(known, _same_artists(neighbor_maps, data, known)).items():
        mine = neighbor_maps.setdefault(artist, {})
        for other, info in neighbors.items():
            mine.setdefault(other, info)
    return neighbor_maps


def _same_artists(cached: Dict[str, Dict[str, Any]], data: Collaborations, known: Set[str]) -> Dict[str, str]:
    """Match artists without a Spotify link to the cached artist they are.

    Otherwise one person is two dots on the map, and routes through them break.
    A name alone isn't enough (there are many Khalids): they must also share a
    collaborator, and only one cached artist may fit.
    """
    friends: Dict[str, Set[str]] = {}
    named: Dict[str, Set[str]] = {}
    for artist, neighbors in cached.items():
        for other, info in neighbors.items():
            friends.setdefault(artist, set()).add(other)
            friends.setdefault(other, set()).add(artist)
            if not is_musicbrainz_id(other):
                named.setdefault(plain(info.get("neighbor_name") or other), set()).add(other)
    unlinked = {m for m, a in data.artists.items() if not a["spotify"] and plain(a["name"]) in named}
    theirs: Dict[str, Set[str]] = {m: set() for m in unlinked}
    for pair in data.pairs:
        for me, other in (pair, pair[::-1]):
            if me in unlinked:
                theirs[me].update(s for s in data.artists[other]["spotify"] if s in known)
    taken = {s for a in data.artists.values() for s in a["spotify"]}
    same: Dict[str, str] = {}
    for mbid in unlinked:
        fits = [s for s in named[plain(data.artists[mbid]["name"])] - taken if friends[s] & theirs[mbid]]
        if len(fits) == 1:
            same[mbid] = fits[0]
    return same


# ----- reading MusicBrainz ----------------------------------------------------
class Client:
    """One request a second, with patience when the server is busy."""

    def __init__(self, get: Optional[Callable[..., Any]] = None, sleep=time.sleep, clock=time.monotonic,
                 attempts: int = 8):
        if get is None:
            import requests

            get = requests.get
        self._get, self._sleep, self._clock = get, sleep, clock
        self._last = float("-inf")
        self._attempts = attempts
        self.requests = 0

    def fetch(self, path: str, **params: Any) -> Optional[Dict[str, Any]]:
        """The decoded reply, or None if MusicBrainz has no such thing."""
        problem = ""
        for attempt in range(self._attempts):
            pause = min(60, 2 ** (attempt + 1))
            wait = 1.1 - (self._clock() - self._last)
            if wait > 0:
                self._sleep(wait)
            self._last = self._clock()
            self.requests += 1
            try:
                reply = self._get(f"{API}/{path}", params={**params, "fmt": "json"},
                                  headers={"User-Agent": USER_AGENT}, timeout=30)
            except OSError as exc:  # requests' own errors are OSErrors
                problem = str(exc)
            else:
                if reply.status_code == 404:
                    return None
                if reply.status_code == 200:
                    return reply.json()
                problem = f"HTTP {reply.status_code} {getattr(reply, 'text', '')[:200]}".strip()
                # Its search now and then answers 400 to a query that works a moment later.
                if reply.status_code not in (400, 429, 500, 502, 503, 504) or (
                        reply.status_code == 400 and (attempt >= 2 or "at most" in problem)):
                    break
                asked = str(getattr(reply, "headers", {}).get("Retry-After", ""))
                if asked.isdigit():
                    pause = min(120, max(pause, int(asked)))
            self._sleep(pause)
        raise RuntimeError(f"MusicBrainz request failed ({path}): {problem}")


def spotify_ids(artist: Dict[str, Any]) -> List[str]:
    """Spotify artist ids linked from a MusicBrainz artist, current links only."""
    found = []
    for relation in artist.get("relations", []):
        match = re.search(r"open\.spotify\.com/artist/([A-Za-z0-9]{22})", relation.get("url", {}).get("resource", ""))
        if match and not relation.get("ended") and match.group(1) not in found:
            found.append(match.group(1))
    return found


# Kinds of release that mean a song properly came out. Not DJ mixes, live albums or compilations.
_PROPER = {"Mixtape/Street", "Soundtrack", "Remix"}


def officially_released(recording: Dict[str, Any]) -> bool:
    """Whether a song is on an official album, single or EP. New releases often have no ISRC listed yet."""
    for release in recording.get("releases") or []:
        group = release.get("release-group") or {}
        if (release.get("status") == "Official" and group.get("primary-type") in ("Album", "Single", "EP")
                and set(group.get("secondary-types") or []) <= _PROPER):
            return True
    return False


def credited_artists(recording: Dict[str, Any], *, isrc_only: bool = True) -> List[Tuple[str, str]]:
    """(mbid, name) for everyone credited on a released song, or [] if it doesn't count.

    An ISRC is the code labels give a commercial recording. Requiring one leaves
    out most bootlegs, fan mashups and radio rips. With ``isrc_only`` off, being
    on an official release counts too.
    """
    if recording.get("video"):
        return []
    if not recording.get("isrcs") and (isrc_only or not officially_released(recording)):
        return []
    if " / " in recording.get("title", ""):
        return []  # nearly always a DJ medley, whose artists never worked together
    people: Dict[str, str] = {}
    for credit in recording.get("artist-credit", []):
        if re.search(r"\bvs\b|\bversus\b", credit.get("joinphrase", ""), re.I):
            return []  # usually two separate songs mixed together
        artist = credit.get("artist") or {}
        name = artist.get("name", "")
        if artist.get("id") == VARIOUS_ARTISTS or name.startswith("["):  # [unknown], [traditional]...
            return []
        if artist.get("id"):
            people[artist["id"]] = name
    return list(people.items()) if 2 <= len(people) <= MAX_ARTISTS_ON_SONG else []


def _better(new: Dict[str, Any], old: Optional[Dict[str, Any]]) -> bool:
    """Prefer the plainest song for a pair: not a remix, then fewest artists, then oldest."""
    def rank(p: Dict[str, Any]) -> tuple:
        return (bool(_ALTERNATE.search(p["song"])), p["artists"], p["date"] or "9999", p["recording"])
    return old is None or rank(new) < rank(old)


class Crawler:
    def __init__(self, data: Collaborations, client: Client, *, max_pages: int = 50,
                 today: Optional[date] = None, refresh_days: int = 120, isrc_only: bool = True):
        self.data, self.client, self.max_pages = data, client, max_pages
        self.today = today or date.today()
        self.refresh_days = refresh_days
        self.isrc_only = isrc_only
        self.failed: Set[str] = set()

    def find_seed(self, name: str) -> Optional[str]:
        """The MusicBrainz id for a name. Needs an exact match, so a typo can't add a stranger."""
        safe = name.replace("\\", "").replace('"', "")
        reply = self.client.fetch("artist", query=f'artist:"{safe}"', limit=10) or {}
        matches = [m for m in reply.get("artists", []) if plain(m["name"]) == plain(name)]
        if not matches:
            return None
        # Plenty of artists are called Khalid or Prince. The one already sharing songs
        # with artists we've read is the one we want; otherwise trust the search order.
        degree = self.data.degrees()
        artist = max(matches, key=lambda m: degree[m["id"]])
        self.data.artists.setdefault(artist["id"], {"name": artist["name"], "spotify": [], "read": None})
        return artist["id"]

    def read_artist(self, mbid: str) -> int:
        """Read one artist's links and songs. Returns how many new pairs that added."""
        artist = self.client.fetch(f"artist/{mbid}", inc="url-rels")
        if artist is None:  # merged into another entry or deleted
            self.failed.add(mbid)
            return 0
        before = len(self.data.pairs)
        # Searching for released songs skips the bootlegs and live takes that make up
        # over half of a big catalog, so it needs far fewer requests than listing it all.
        # If the search is down or finds nothing, list everything instead.
        try:
            found = self._read_songs("count", query=f"arid:{mbid} AND isrc:* AND video:false")
        except RuntimeError:
            found = 0
        if not found:
            self._read_songs("recording-count", artist=mbid, inc="artist-credits+isrcs")
        # Set last, so an interrupted artist is read again next time.
        self.data.artists[mbid] = {
            "name": artist["name"], "spotify": spotify_ids(artist), "read": self.today.isoformat(),
        }
        return len(self.data.pairs) - before

    def _read_songs(self, total: str, **which: Any) -> int:
        """Add every song in a paged list. ``total`` is what the reply calls its full length."""
        count = 0
        for page in range(self.max_pages):
            reply = self.client.fetch("recording", **which, limit=PAGE, offset=page * PAGE) or {}
            for recording in reply.get("recordings", []):
                self.add_song(recording)
            count = reply.get(total, 0)
            if (page + 1) * PAGE >= count:
                break
        return count

    def add_song(self, recording: Dict[str, Any]) -> None:
        people = credited_artists(recording, isrc_only=self.isrc_only)
        song = {
            "song": recording["title"], "recording": recording["id"],
            "artists": len(people), "date": recording.get("first-release-date") or "",
        } if people else {}
        for i, (a, name) in enumerate(people):
            self.data.artists.setdefault(a, {"name": name, "spotify": [], "read": None})
            for b, _ in people[i + 1:]:
                if _better(song, self.data.pairs.get(_pair(a, b))):
                    self.data.pairs[_pair(a, b)] = song

    def next_artist(self, seeds: Iterable[str]) -> Optional[str]:
        """Unread seeds, then the best-connected unread artist, then anyone out of date."""
        def unread(m: str) -> bool:
            return m in self.data.artists and self.data.artists[m]["read"] is None and m not in self.failed

        for mbid in seeds:
            if unread(mbid):
                return mbid
        for mbid, _ in sorted(self.data.degrees().items(), key=lambda kv: (-kv[1], kv[0])):
            if unread(mbid):
                return mbid
        cutoff = (self.today - timedelta(days=self.refresh_days)).isoformat()
        stale = [(a["read"], m) for m, a in self.data.artists.items() if a["read"] and a["read"] < cutoff]
        return min(stale)[1] if stale else None


def main(argv: Optional[List[str]] = None) -> None:
    parser = argparse.ArgumentParser(description="Add collaborations from MusicBrainz to the data file.")
    parser.add_argument("--artists", type=int, default=1000, help="most artists to read this run")
    parser.add_argument("--minutes", type=float, default=60, help="stop after this long")
    parser.add_argument("--file", type=Path, default=DATA_FILE)
    args = parser.parse_args(argv)

    started = time.monotonic()
    data = Collaborations.load(args.file)
    crawler = Crawler(data, Client())

    def out_of_time() -> bool:
        return time.monotonic() - started > args.minutes * 60

    # Skip the search for seeds already read.
    known = {plain(a["name"]) for a in data.artists.values() if a["read"]}
    waiting = [n for n in seed_names(SEED_FILE) if plain(n) not in known]
    seeds: List[str] = []

    read = failures = 0
    try:
        while read < args.artists and not out_of_time():
            mbid = None
            try:
                if waiting:  # one seed at a time, so an early stop still saves something
                    name = waiting.pop(0)
                    mbid = crawler.find_seed(name)
                    if mbid is None:
                        print(f"seed not found: {name}", flush=True)
                        continue
                    seeds.append(mbid)
                mbid = crawler.next_artist(seeds)
                if mbid is None:
                    break
                added = crawler.read_artist(mbid)
            except RuntimeError as exc:  # skip this one; give up only if nothing works
                print(exc, flush=True)
                if mbid:
                    crawler.failed.add(mbid)
                failures += 1
                if failures >= 5:
                    print("five failures in a row, stopping", flush=True)
                    break
                continue
            failures = 0
            read += 1
            print(f"{read:5} {data.artists[mbid]['name']}: +{added}", flush=True)
            if read % 25 == 0:
                data.save(args.file)
    finally:
        data.save(args.file)
        done = sum(1 for a in data.artists.values() if a["read"])
        print(f"\n{len(data.artists)} artists ({done} read), {len(data.pairs)} pairs, "
              f"{crawler.client.requests} requests", flush=True)


if __name__ == "__main__":
    main()
