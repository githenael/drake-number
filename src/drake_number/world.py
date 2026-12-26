"""Every collaboration we know, held in memory, and the routes through it.

The base is ``full_data``'s file: every artist in MusicBrainz who has a proper
song with someone else. On top go songs that searches found since that export.
Until the file has been downloaded, the small data file that ships with the app
stands in for it.

**Compact.** Artists and songs are numbered. Edges are flat arrays sorted by
artist (CSR), and names are one long string with an array of where each starts,
so hundreds of thousands of artists fit in tens of megabytes.

**Fast.** A route is found by growing a circle around each artist, always the
smaller one next, until they touch. That visits a tiny part of the graph. Whole
levels are finished before comparing, so the result is truly the shortest, and
all equally short routes come out of the same search.

**Sensible.** Among equally short routes, the best one goes through people who
work together often and whom people have heard of. That score never makes a
route longer: it only picks between routes of the same length.
"""
from __future__ import annotations

import heapq
import json
import math
import threading
import zipfile
from array import array
from collections import OrderedDict
from pathlib import Path
from typing import Any, Dict, Iterable, List, NamedTuple, Optional, Tuple

from . import musicbrainz as mb

# How good a match is: a word in another name, a word in their name, another name, their name
MATCH = (0.02, 0.3, 0.05, 1.0)
EXACT = 30  # and all of it, not just the start
SONGS_PER_STEP = 6  # songs drawn on each step of the map


class Text:
    """Many strings stored end to end."""

    def __init__(self, blob: bytes, starts: array):
        self.blob, self.starts = blob, starts

    @classmethod
    def of(cls, items: Iterable[str]) -> "Text":
        blob, starts = bytearray(), array("I", [0])
        for item in items:
            blob += item.encode()
            starts.append(len(blob))
        return cls(bytes(blob), starts)

    def __len__(self) -> int:
        return len(self.starts) - 1

    def raw(self, i: int) -> bytes:
        return self.blob[self.starts[i]:self.starts[i + 1]]

    def __getitem__(self, i: int) -> str:
        return self.raw(i).decode()


def _uuid(raw: bytes) -> str:
    h = raw.hex()
    return f"{h[:8]}-{h[8:12]}-{h[12:16]}-{h[16:20]}-{h[20:]}"


def _find_sorted(blob: bytes, want: bytes, count: int) -> Optional[int]:
    """Where ``want`` is among ``count`` sorted items of its size, stored end to end."""
    size, lo, hi = len(want), 0, count
    while lo < hi:
        mid = (lo + hi) // 2
        if blob[size * mid:size * mid + size] < want:
            lo = mid + 1
        else:
            hi = mid
    return lo if lo < count and blob[size * lo:size * lo + size] == want else None


class Edge(NamedTuple):
    to: int
    song: str
    song_id: str
    strength: int  # songs together, each worth 100 if it's just the two of them and less with more people


class Routes(NamedTuple):
    """Every shortest route between two artists. ``levels[i]`` is {artist: [edges to level i+1]}."""

    source: int
    target: int
    levels: List[Dict[int, List[Edge]]]


class World:
    def __init__(self) -> None:
        self.about: Dict[str, Any] = {"exported": "", "artists": 0, "pairs": 0}
        self.complete = False  # True for the full export, which has everything MusicBrainz listed that day
        self._ids = b""
        self._names, self._notes = Text.of([]), Text.of([])
        self._known = array("I")
        self._offsets, self._targets = array("I", [0]), array("I")
        self._edge_songs, self._edge_counts = array("I"), array("H")
        self._song_ids, self._songs = b"", Text.of([])
        self._keys, self._key_artists, self._key_kinds = Text.of([]), array("I"), b""
        self._spotify_ids, self._spotify_artists = b"", array("I")
        self._new_spotify: Dict[str, int] = {}
        # Found since: artists numbered after the base ones, and extra edges
        self._n = 0
        self._new: List[Tuple[str, str]] = []  # (mbid, name)
        self._new_index: Dict[str, int] = {}
        self._extra: Dict[int, List[Edge]] = {}
        self.extra_pairs = 0
        self._recent: "OrderedDict[Tuple[int, int], Optional[Routes]]" = OrderedDict()
        self._recent_lock = threading.Lock()

    # ----- loading -----
    @classmethod
    def from_file(cls, path: Path) -> "World":
        w = cls()
        with zipfile.ZipFile(path) as z:
            w.about = json.loads(z.read("about.json"))
            if w.about.get("format") != 1:
                raise ValueError(f"unknown data format {w.about.get('format')}")

            def numbers(name: str, kind: str) -> array:
                out = array(kind)
                out.frombytes(z.read(name))
                return out

            text = lambda name: Text(z.read(name), numbers(name + ".at", "I"))
            w._ids, w._song_ids = z.read("artist_ids"), z.read("song_ids")
            w._names, w._notes, w._songs = text("artist_names"), text("artist_notes"), text("song_names")
            w._known = numbers("artist_known", "I")
            w._offsets, w._targets = numbers("offsets", "I"), numbers("targets", "I")
            w._edge_songs, w._edge_counts = numbers("edge_songs", "I"), numbers("edge_counts", "H")
            w._keys, w._key_artists = text("search_keys"), numbers("search_artists", "I")
            w._key_kinds = z.read("search_kinds")
            w._spotify_ids, w._spotify_artists = z.read("spotify_ids"), numbers("spotify_artists", "I")
        w._n = len(w._names)
        w.complete = True
        return w

    @classmethod
    def from_collaborations(cls, data: mb.Collaborations) -> "World":
        """A small world from the data file that ships with the app."""
        w = cls()
        w.about.update(artists=len(data.artists), pairs=len(data.pairs))
        for m, a in data.artists.items():
            w.add_artist(m, a["name"], a["spotify"])
        for (a, b), song in data.pairs.items():
            w.add_pair(a, b, song)
        w.extra_pairs = 0
        return w

    # ----- adding what searches find -----
    def add_artist(self, mbid: str, name: str, spotify: Iterable[str] = ()) -> int:
        i = self.index(mb.PREFIX + mbid)
        if i is None:
            i = self._n + len(self._new)
            self._new.append((mbid, name))
            self._new_index[mbid] = i
        for sid in spotify:
            self._new_spotify.setdefault(sid, i)
        return i

    def add_pair(self, a: str, b: str, song: Dict[str, Any]) -> bool:
        """Add a song by two artists already here. False if they had one."""
        u, v = self.index(mb.PREFIX + a), self.index(mb.PREFIX + b)
        if u is None or v is None or u == v or self.edge(u, v):
            return False
        for x, y in ((u, v), (v, u)):
            self._extra.setdefault(x, []).append(Edge(y, song["song"], mb.PREFIX + song["recording"], round(100 / max(1, song.get("artists", 2) - 1))))
        with self._recent_lock:
            self.extra_pairs += 1
            self._recent.clear()
        return True

    # ----- artists -----
    def __len__(self) -> int:
        return self._n + len(self._new)

    def index(self, artist_id: str) -> Optional[int]:
        """The number of an artist, from ``mb:<mbid>`` or a Spotify id MusicBrainz lists."""
        if not artist_id.startswith(mb.PREFIX):
            k = _find_sorted(self._spotify_ids, artist_id.encode(), len(self._spotify_artists)) if len(artist_id) == 22 else None
            return self._new_spotify.get(artist_id) if k is None else self._spotify_artists[k]
        mbid = artist_id[len(mb.PREFIX):]
        if mbid in self._new_index:
            return self._new_index[mbid]
        try:
            want = bytes.fromhex(mbid.replace("-", ""))
        except ValueError:
            return None
        return _find_sorted(self._ids, want, self._n)

    def in_base(self, i: int) -> bool:
        return i < self._n

    def id(self, i: int) -> str:
        return mb.PREFIX + (_uuid(self._ids[16 * i:16 * i + 16]) if i < self._n else self._new[i - self._n][0])

    def name(self, i: int) -> str:
        return self._names[i] if i < self._n else self._new[i - self._n][1]

    def note(self, i: int) -> str:
        return self._notes[i] if i < self._n else ""

    def known(self, i: int) -> int:
        """How well known someone is (see ``full_data.FAME``)."""
        return self._known[i] if i < self._n else self.degree(i)

    def fame(self, i: int) -> int:
        """How well known someone is, from 0 to 100."""
        if i < self._n:  # runs from about 40 (one page about them) to 100,000 (a household name)
            return max(0, min(100, round(12.5 * (math.log(1 + self._known[i]) - 3.5))))
        return min(100, round(20 * math.log(1 + self.degree(i))))

    def distance(self, s: int, t: int) -> Optional[int]:
        """Songs on the shortest route, or None if nothing connects them."""
        found = self.routes(s, t)
        return None if found is None else len(found.levels)

    # ----- edges -----
    def degree(self, i: int) -> int:
        base = self._offsets[i + 1] - self._offsets[i] if i < self._n else 0
        return base + len(self._extra.get(i, ()))

    def _around(self, i: int) -> Iterable[int]:
        if i < self._n:
            yield from self._targets[self._offsets[i]:self._offsets[i + 1]]
        for e in self._extra.get(i, ()):
            yield e.to

    def _base_edge(self, pos: int) -> Edge:
        s = self._edge_songs[pos]
        return Edge(self._targets[pos], self._songs[s], mb.PREFIX + _uuid(self._song_ids[16 * s:16 * s + 16]),
                    self._edge_counts[pos])

    def edge(self, u: int, v: int) -> Optional[Edge]:
        if u < self._n and v < self._n:
            lo, hi = self._offsets[u], self._offsets[u + 1]
            end = hi
            while lo < hi:
                mid = (lo + hi) // 2
                if self._targets[mid] < v:
                    lo = mid + 1
                else:
                    hi = mid
            if lo < end and self._targets[lo] == v:
                return self._base_edge(lo)
        return next((e for e in self._extra.get(u, ()) if e.to == v), None)

    # ----- routes -----
    def routes(self, s: int, t: int) -> Optional[Routes]:
        """Every shortest route from ``s`` to ``t``, or None if nothing connects them."""
        key = (s, t)
        with self._recent_lock:
            if key in self._recent:
                self._recent.move_to_end(key)
                return self._recent[key]
            pairs = self.extra_pairs
        found = self._search(s, t)
        with self._recent_lock:
            if pairs == self.extra_pairs:  # nothing was added while we looked
                self._recent[key] = found
            while len(self._recent) > 500:
                self._recent.popitem(last=False)
        return found

    def _search(self, s: int, t: int) -> Optional[Routes]:
        if s == t:
            return Routes(s, t, [])
        # rings[side][d]: artists exactly d songs from that side
        rings: Tuple[List[set], List[set]] = ([{s}], [{t}])
        seen: Tuple[set, set] = ({s}, {t})
        while True:
            work = [sum(self.degree(i) for i in side[-1]) for side in rings]
            if not all(work):
                return None  # one circle can't grow: everyone it can reach has been seen
            side = 0 if work[0] <= work[1] else 1
            ring = set()
            for i in rings[side][-1]:
                ring.update(self._around(i))
            ring -= seen[side]
            if not ring:
                return None
            seen[side].update(ring)
            rings[side].append(ring)
            meet = ring & rings[1 - side][-1]
            if meet:
                break

        # Artists on some shortest route, level by level, walking back from where the circles met
        left, right = [meet], [meet]
        for side, line in ((0, left), (1, right)):
            for ring in reversed(rings[side][:-1]):
                back = set()
                for i in line[-1]:
                    back.update(ring.intersection(self._around(i)))
                line.append(back)
        layers = left[::-1] + right[1:]
        levels = []
        for here, after in zip(layers, layers[1:]):
            levels.append({u: [e for v in after.intersection(self._around(u)) if (e := self.edge(u, v))] for u in here})
        return Routes(s, t, levels)

    # ----- the strongest route -----
    def strongest(self, s: int, t: int) -> Optional[List[Tuple[int, Edge]]]:
        """The route whose artists have worked together the most, even if it takes more songs.

        Every step costs 1, plus more the less the two have made together: 1 + 1
        divided by their songs (a duet counts as one, a song by five as a
        quarter). So a single duet costs 2, and two steps between regular
        partners cost about the same. The strongest route is the cheapest.

        Costs differ, so a breadth-first search won't do. This is Dijkstra's
        algorithm from both ends: always go on from the cheapest artist reached,
        and stop when the cheapest left on both sides together can't beat the
        best route found. The shortest route is the first one to beat, which
        keeps the search from wandering.
        """
        if s == t:
            return []
        shortest = self.routes(s, t)
        if shortest is None:
            return None
        line = [s] + [self._at(step["next_artist_id"]) for step in self.draw(shortest)["path"]]
        steps = lambda line: [(u, e) for u, v in zip(line, line[1:]) if (e := self.edge(u, v))]
        cost: Tuple[Dict[int, float], Dict[int, float]] = ({s: 0.0}, {t: 0.0})
        came: Tuple[Dict[int, int], Dict[int, int]] = ({}, {})
        heaps: Tuple[List[Tuple[float, int]], List[Tuple[float, int]]] = ([(0.0, s)], [(0.0, t)])
        settled: Tuple[set, set] = (set(), set())
        best, meet = sum(1 + 100 / (e.strength or 1) for _, e in steps(line)), None
        while heaps[0] and heaps[1] and heaps[0][0][0] + heaps[1][0][0] < best:
            side = 0 if heaps[0][0][0] <= heaps[1][0][0] else 1
            mine, theirs = cost[side], cost[1 - side]
            so_far, u = heapq.heappop(heaps[side])
            if u in settled[side]:
                continue
            settled[side].add(u)
            across = heaps[1 - side][0][0]  # what anyone the other side hasn't settled still has to pay
            for v, step in self._costs(u):
                total = so_far + step
                if total + (theirs[v] if v in settled[1 - side] else across) < best and total < mine.get(v, math.inf):
                    mine[v] = total
                    came[side][v] = u
                    heapq.heappush(heaps[side], (total, v))
                    if v in theirs and total + theirs[v] < best:
                        best, meet = total + theirs[v], v
        if meet is not None:
            line = [meet]
            while line[0] != s:
                line.insert(0, came[0][line[0]])
            while line[-1] != t:
                line.append(came[1][line[-1]])
        return steps(line)

    def _at(self, artist_id: str) -> int:
        i = self.index(artist_id)
        assert i is not None
        return i

    def _costs(self, u: int) -> Iterable[Tuple[int, float]]:
        """(collaborator, cost of that step) for everyone ``u`` has a song with."""
        if u < self._n:
            lo, hi = self._offsets[u], self._offsets[u + 1]
            for v, strength in zip(self._targets[lo:hi], self._edge_counts[lo:hi]):
                yield v, 1 + 100 / (strength or 1)
        for e in self._extra.get(u, ()):
            yield e.to, 1 + 100 / (e.strength or 1)

    def draw_strongest(self, line: List[Tuple[int, Edge]]) -> Dict[str, Any]:
        """The strongest route, with how well each pair knows each other."""
        return {"steps": len(line), "path": [
            {"from_artist": self.name(u), "to_artist": self.name(e.to), "track_id": e.song_id, "track_name": e.song,
             "bond": "strong" if e.strength >= 300 else "some" if e.strength > 100 else "once"} for u, e in line]}

    def _likely(self, e: Edge, last: bool) -> float:
        """How good a step is: they work together a lot, and people know who it leads to."""
        return 3 * math.log1p(e.strength / 25) + (0.0 if last else 0.4 * math.log1p(self.known(e.to)))

    def draw(self, r: Routes, per_step: int = SONGS_PER_STEP) -> Dict[str, Any]:
        """The routes as a map of songs, best first, and the best single route.

        Each step shows at most ``per_step`` songs, but every song shown leads
        somewhere, so no line dead-ends.
        """
        n = len(r.levels)
        after: Dict[int, float] = {r.target: 0.0}  # best score from an artist to the end
        ways: Dict[int, int] = {r.target: 1}
        for k in range(n - 1, -1, -1):
            best_here, ways_here = {}, {}
            for u, edges in r.levels[k].items():
                best_here[u] = max(self._likely(e, k == n - 1) + after[e.to] for e in edges)
                ways_here[u] = sum(ways[e.to] for e in edges)
            after, ways = {**after, **best_here}, {**ways, **ways_here}

        songs: List[Dict[str, Any]] = []
        links: List[Dict[str, str]] = []
        path: List[Dict[str, str]] = []
        artists = {self.id(r.source): self.name(r.source)}
        truncated = False
        standing, before = [r.source], {}
        here = r.source
        for k, level in enumerate(r.levels):
            score = lambda e: self._likely(e, k == n - 1) + after[e.to]
            options = sorted(((u, e) for u in standing for e in level[u]), key=lambda o: (-score(o[1]), o[1].to))
            first = {}
            for u, e in options:  # the best way on for every artist we stand on
                first.setdefault(u, (u, e))
            chosen = list(first.values())
            chosen += [o for o in options if o not in chosen][:max(0, per_step - len(chosen))]
            truncated = truncated or len(chosen) < len(options)
            chosen.sort(key=lambda o: (standing.index(o[0]), -score(o[1])))  # keeps lines from crossing

            step = max(level[here], key=lambda e: (score(e), -e.to))
            path.append({"artist_id": self.id(here), "artist_name": self.name(here), "via_track_name": step.song,
                         "track_id": step.song_id, "next_artist_id": self.id(step.to), "next_artist_name": self.name(step.to)})
            here = step.to

            ends: Dict[int, List[str]] = {}
            for u, e in chosen:
                a, b = self.id(u), self.id(e.to)
                sid = f"{k}:{a}:{b}"
                artists[b] = self.name(e.to)
                songs.append({"id": sid, "step": k, "track_id": e.song_id, "track_name": e.song,
                              "from_id": a, "to_id": b, "artists": [self.name(u), self.name(e.to)]})
                links += [{"from": p, "to": sid, "via": self.name(u)} for p in before.get(u, ())]
                ends.setdefault(e.to, []).append(sid)
            before, standing = ends, list(ends)
        return {"steps": n, "route_count": ways[r.source], "path": path, "artists": artists, "songs": songs,
                "links": links, "truncated": truncated,
                "source": {"id": self.id(r.source), "name": self.name(r.source)},
                "target": {"id": self.id(r.target), "name": self.name(r.target)}}

    # ----- finding an artist by name -----
    def find(self, text: str, limit: int) -> List[int]:
        """Artists for what someone has typed so far, likeliest first. Forgives one wrong letter."""
        want = mb.plain(text)
        if not any(c.isalnum() for c in want):
            return []
        found = self._score(want) or (self._score_misspelled(want) if len(want) > 4 else {})
        return heapq.nsmallest(limit, found, key=lambda i: (-found[i], i))

    def find_exact(self, text: str) -> List[int]:
        """Artists who go by exactly this name, or are also known by it, likeliest first."""
        want = mb.plain(text)
        found = self._score(want, whole=True) or self._score("the" + want, whole=True)  # "weeknd"
        return sorted(found, key=lambda i: (-found[i], i))

    def _score(self, want: str, whole: bool = False) -> Dict[int, float]:
        """How likely each artist is to be who they mean: how well it matches, times how well known they are."""
        out: Dict[int, float] = {}
        for i, match in self._matches(want, whole):
            score = match * (1 + self.known(i))
            if score > out.get(i, 0):
                out[i] = score
        return out

    def _score_misspelled(self, want: str) -> Dict[int, float]:
        letters = "abcdefghijklmnopqrstuvwxyz"
        near = {want[:i] + c + want[i + 1:] for i in range(len(want)) for c in letters}  # one wrong
        near |= {want[:i] + want[i + 1:] for i in range(len(want))}  # one extra
        near |= {want[:i] + c + want[i:] for i in range(len(want)) for c in letters}  # one missing
        near |= {want[:i] + want[i + 1] + want[i] + want[i + 2:] for i in range(len(want) - 1)}  # two swapped
        out: Dict[int, float] = {}
        for word in near:
            for i, score in self._score(word).items():
                out[i] = max(score, out.get(i, 0))
        return out

    def _matches(self, want: str, whole: bool = False) -> Iterable[Tuple[int, float]]:
        """(artist, how good a match) for every name, other name or later word starting with ``want``."""
        raw = want.encode()
        lo, hi = 0, len(self._keys)
        while lo < hi:
            mid = (lo + hi) // 2
            if self._keys.raw(mid) < raw:
                lo = mid + 1
            else:
                hi = mid
        for k in range(lo, len(self._keys)):
            key = self._keys.raw(k)
            if not key.startswith(raw) or (whole and key != raw):
                break
            kind = self._key_kinds[k]
            if kind >= 2 or not whole:
                yield self._key_artists[k], MATCH[kind] * (EXACT if key == raw and kind >= 2 else 1)
        for j, (_, name) in enumerate(self._new):
            p = mb.plain(name)
            if p == want:
                yield self._n + j, MATCH[3] * EXACT
            elif whole:
                continue
            elif p.startswith(want):
                yield self._n + j, MATCH[3]
            elif len(want) > 2 and any(mb.plain(w).startswith(want) for w in name.split()[1:]):
                yield self._n + j, MATCH[1]
