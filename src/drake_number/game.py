"""Six Degrees game: connect two artists through songs, against the clock.

Pure game logic over an ``ArtistGraph`` (no web framework, no Spotify calls),
so every rule is unit-testable:

* **Puzzles.** The daily puzzle is chosen deterministically from the date
  (a SHA-256 of the date seeds the RNG), so everyone gets the same pair without
  storing anything. Pairs come from a pool of well-connected artists and are
  picked 2-4 hops apart, so they're neither trivial nor impossible. ``par`` is
  the true shortest path, from one BFS.

* **Validating a hop.** The player types an artist name. We only look among
  the current artist's collaborators (one CSR slice), match on a normalized
  name, and confirm the edge with a binary search. No search of the whole
  graph, no API call.

* **Autocomplete.** All artist names, normalized and sorted once; a prefix
  query is two binary searches into that list.

* **Runs live on the server.** ``start`` returns a run id; the server records
  the start time and the chain, so the time limit and the score can't be
  faked by the client. Runs are kept in a bounded LRU (an ``OrderedDict``):
  O(1) get/put, oldest evicted first.

* **Score.** Reaching the target is worth 1000. Each hop over par costs 200.
  Unused time is worth up to 300. Each song adds up to 100 for rarity
  (100 - how well known it is), so a deep cut beats the radio hit.
"""
from __future__ import annotations

import hashlib
import heapq
import os
import random
import re
import secrets
import time
import unicodedata
from bisect import bisect_left
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional

from .graph import ArtistGraph

TIME_LIMIT_SECONDS = int(os.getenv("GAME_TIME_LIMIT_SECONDS", "90"))
BASE_POINTS = 1000
NEW_ROUTE_BONUS = 250  # beat the shortest route we knew about
EXTRA_HOP_PENALTY = 200
MAX_TIME_BONUS = 300
MAX_RARITY_PER_HOP = 100
UNKNOWN_POPULARITY = 50
MAX_RUNS = 5000


def normalize(name: str) -> str:
    """Case-, accent- and punctuation-insensitive key: 'The Weeknd' -> 'weeknd'."""
    name = name.translate({ord("$"): "s", ord("!"): "i"}) if re.search(r"\w[$!]\w", name) else name  # A$AP, P!nk
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().casefold()
    s = re.sub(r"[^a-z0-9 ]+", "", s).strip()
    if s.startswith("the "):
        s = s[4:]
    return s.replace(" ", "")


# Other names people type, normalized -> how the artist is listed now.
OTHER_NAMES = {
    "kanye": "ye", "kanyewest": "ye",
    "pdiddy": "diddy", "puffdaddy": "diddy",
    "hova": "jayz", "champagnepapi": "drake", "badgalriri": "rihanna", "abel": "weeknd",
}


@dataclass(frozen=True)
class Puzzle:
    puzzle_id: str
    source_id: str
    source_name: str
    target_id: str
    target_name: str
    par: Optional[int]  # None: not connected in the graph we have
    time_limit: int = TIME_LIMIT_SECONDS


@dataclass(frozen=True)
class Hop:
    artist_id: str
    artist_name: str
    track_id: str
    track_name: str
    popularity: Optional[int]


@dataclass
class Run:
    run_id: str
    puzzle: Puzzle
    started_at: float
    hops: List[Hop] = field(default_factory=list)
    finished: bool = False
    verifications: int = 0  # live Spotify checks used on guesses we didn't know

    @property
    def current_id(self) -> str:
        return self.hops[-1].artist_id if self.hops else self.puzzle.source_id


class GameError(ValueError):
    pass


class UnknownLink(GameError):
    """The guess isn't linked in our graph; the API may check it live."""

    def __init__(self, message: str, *, current_id: str, guess: str):
        super().__init__(message)
        self.current_id = current_id
        self.guess = guess


class Game:
    def __init__(
        self,
        graph: ArtistGraph,
        *,
        track_popularity: Callable[[str], Optional[int]] = lambda _tid: None,
        artist_popularity: Optional[Dict[str, int]] = None,
        min_degree: int = 2,
        min_popularity: Optional[int] = None,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.graph = graph
        self._track_popularity = track_popularity
        self._clock = clock
        self._runs: "OrderedDict[str, Run]" = OrderedDict()

        artist_popularity = artist_popularity or {}
        self.pool: List[int] = sorted(
            v
            for v in range(len(graph))
            if graph.degree(v) >= min_degree
            and (
                min_popularity is None
                or artist_popularity.get(graph.artist_id(v), 0) >= min_popularity
            )
        )
        # Sorted (normalized name, index) pairs for prefix autocomplete.
        self._names = sorted((normalize(graph.name(v)), v) for v in range(len(graph)))
        self._name_keys = [k for k, _ in self._names]

    # ----- puzzles ---------------------------------------------------------------
    def daily(self, date: str) -> Puzzle:
        """Same pair for everyone on ``date`` (YYYY-MM-DD), 2-4 hops apart."""
        seed = int.from_bytes(hashlib.sha256(f"drake-number:{date}".encode()).digest()[:8], "big")
        return self._random_pair(random.Random(seed), puzzle_id=date)

    def random_puzzle(self) -> Puzzle:
        return self._random_pair(random.Random(secrets.randbits(64)), puzzle_id="random")

    def custom(self, source_id: str, target_id: str) -> Puzzle:
        g = self.graph
        s, t = g.index_of(source_id), g.index_of(target_id)
        if s is None or t is None:
            raise GameError("One of those artists isn't in the game yet. Try someone else.")
        if s == t:
            raise GameError("Pick two different artists.")
        pos = g.edge(s, t)
        if pos is not None:
            _, track_name = g.edge_track(pos)
            raise GameError(
                f"{g.name(s)} and {g.name(t)} already have a song together: \u201c{track_name}\u201d. "
                "Pick two artists who don't."
            )
        par = g.bfs_from(source_id).distance(target_id)
        return Puzzle("custom", source_id, g.name(s), target_id, g.name(t), par)

    def _random_pair(self, rng: random.Random, puzzle_id: str) -> Puzzle:
        g = self.graph
        if len(self.pool) < 2:
            raise GameError("There aren't enough artists in the game yet.")
        for _ in range(40):
            s = rng.choice(self.pool)
            table = g.bfs_from(g.artist_id(s))
            options = [v for v in self.pool if 2 <= table.dist[v] <= 4]
            if options:
                # Most famous pairs are two songs apart. Pick a longer route half the time,
                # as long as there are enough of them not to repeat.
                longer = [v for v in options if table.dist[v] > 2]
                t = rng.choice(longer if len(longer) >= 5 and rng.random() < 0.5 else options)
                return Puzzle(
                    puzzle_id, g.artist_id(s), g.name(s), g.artist_id(t), g.name(t), table.dist[t]
                )
        # Small graphs: fall back to any pair at least 2 steps apart.
        for s in self.pool:
            table = g.bfs_from(g.artist_id(s))
            for t in self.pool:
                d = table.dist[t]
                if d is not None and d >= 2:
                    return Puzzle(puzzle_id, g.artist_id(s), g.name(s), g.artist_id(t), g.name(t), d)
        raise GameError(
            "There aren't enough artists in the game yet."
        )

    # ----- autocomplete ------------------------------------------------------------
    def suggest(self, prefix: str, limit: int = 8) -> List[Dict[str, str]]:
        """Artists whose name starts with ``prefix``, best-connected first."""
        key = normalize(prefix)
        keys = [key] if key else []
        # Names are indexed without a leading "the", so "the w" should also try "w".
        raw = normalize("x " + prefix)[1:]  # same cleanup, but keeps a leading "the"
        if raw.startswith("the") and raw[3:] and raw[3:] != key:
            keys.append(raw[3:])
        found: set = set()
        exact: set = set()
        for k in keys:
            i = bisect_left(self._name_keys, k)  # first name >= prefix
            while i < len(self._names) and self._names[i][0].startswith(k):
                found.add(self._names[i][1])
                if self._names[i][0] == k:
                    exact.add(self._names[i][1])
                i += 1
            if len(k) >= 3:
                for other, listed in OTHER_NAMES.items():
                    if other.startswith(k):
                        found.update(self._named(listed))
        g = self.graph
        best = heapq.nsmallest(limit, found, key=lambda v: (v not in exact, -g.degree(v), g.name(v), v))
        return [{"id": g.artist_id(v), "name": g.name(v)} for v in best]

    def _named(self, key: str) -> List[int]:
        """Artists whose normalized name is exactly ``key``."""
        i = bisect_left(self._name_keys, key)
        out = []
        while i < len(self._names) and self._names[i][0] == key:
            out.append(self._names[i][1])
            i += 1
        return out

    def resolve_artist(self, text: str) -> str:
        """Turn an artist id or a typed name ("kanye") into an artist id.

        Exact id first, then an exact name match, then the first autocomplete
        match, so a typed prefix works the same as picking from the dropdown.
        """
        text = (text or "").strip()
        if not text:
            raise GameError("Type a start artist and an end artist.")
        if self.graph.index_of(text) is not None:
            return text
        key = normalize(text)
        matches = self.suggest(text, limit=8)
        for m in matches:
            if normalize(m["name"]) in (key, OTHER_NAMES.get(key)):
                return m["id"]
        if matches:
            return matches[0]["id"]
        raise GameError(
            f"{text} isn't in the game yet. Try someone else."
        )

    # ----- runs --------------------------------------------------------------------
    def start(self, puzzle: Puzzle) -> Run:
        run = Run(secrets.token_urlsafe(9), puzzle, self._clock())
        self._runs[run.run_id] = run
        while len(self._runs) > MAX_RUNS:
            self._runs.popitem(last=False)  # evict the oldest run
        return run

    def get_run(self, run_id: str) -> Run:
        run = self._runs.get(run_id)
        if run is None:
            raise GameError("That game expired. Tap Play again.")
        self._runs.move_to_end(run_id)
        return run

    def seconds_left(self, run: Run) -> float:
        return max(0.0, run.puzzle.time_limit - (self._clock() - run.started_at))

    def guess(self, run_id: str, guess: str) -> Hop:
        """Add the next artist if they share a song with the current one."""
        run = self.get_run(run_id)
        if run.finished:
            raise GameError("This game is over. Tap Play again.")
        if self.seconds_left(run) <= 0:
            run.finished = True
            raise GameError("Time's up!")
        g = self.graph
        u = g.index_of(run.current_id)
        assert u is not None
        v = self._resolve_neighbor(u, guess)
        if v is None:
            raise UnknownLink(
                f"No song found with {g.name(u)} and {guess.strip()}. Try someone else.",
                current_id=run.current_id,
                guess=guess,
            )
        pos = g.edge(u, v)
        assert pos is not None
        track_id, track_name = g.edge_track(pos)
        hop = Hop(g.artist_id(v), g.name(v), track_id, track_name, self._popularity(track_id))
        run.hops.append(hop)
        if hop.artist_id == run.puzzle.target_id:
            run.finished = True
            return hop
        # One step away: the last song is a given, so fill it in instead of making
        # the player type the end artist's name.
        t = g.index_of(run.puzzle.target_id)
        last = g.edge(v, t) if t is not None else None
        if last is not None:
            tid, tname = g.edge_track(last)
            run.hops.append(Hop(run.puzzle.target_id, run.puzzle.target_name, tid, tname, self._popularity(tid)))
            run.finished = True
        return hop

    def credit_time(self, run_id: str, seconds: float) -> None:
        """Give back time the player spent waiting on a live check."""
        run = self.get_run(run_id)
        run.started_at += max(0.0, seconds)

    def undo(self, run_id: str) -> None:
        run = self.get_run(run_id)
        if run.hops and not run.finished:
            run.hops.pop()

    def finish(self, run_id: str) -> Dict:
        run = self.get_run(run_id)
        run.finished = True
        return self.score(run)

    def _resolve_neighbor(self, u: int, guess: str) -> Optional[int]:
        g = self.graph
        direct = g.index_of(guess)  # an exact artist id (from autocomplete)
        if direct is not None and g.edge(u, direct) is not None:
            return direct
        key = normalize(guess)
        if not key:  # only symbols, or a script we don't index
            return None
        keys = (key, OTHER_NAMES.get(key))
        matches = [v for v in g.neighbors(u) if normalize(g.name(v)) in keys]  # O(degree)
        return max(matches, key=g.degree) if matches else None

    def _popularity(self, track_id: str) -> Optional[int]:
        try:
            return self._track_popularity(track_id) if track_id else None
        except Exception:
            return None

    # ----- scoring -----------------------------------------------------------------
    def score(self, run: Run) -> Dict:
        p = run.puzzle
        reached = bool(run.hops) and run.hops[-1].artist_id == p.target_id
        hops = len(run.hops)
        left = self.seconds_left(run)

        rarity = [rarity_points(h.popularity) for h in run.hops]
        # The player found a route shorter than the one we knew when the puzzle
        # was made (or one where we knew none). Their songs were checked, so it's real.
        beat = reached and (p.par is None or hops < p.par)
        best = hops if beat else p.par
        if reached:
            extra = max(0, hops - (best or hops))
            points = {
                "base": BASE_POINTS,
                "extra_hops": -EXTRA_HOP_PENALTY * extra,
                "time_bonus": round(MAX_TIME_BONUS * left / p.time_limit),
                "rarity": sum(rarity),
                "new_route": NEW_ROUTE_BONUS if beat else 0,
            }
        else:
            points = {"base": 0, "extra_hops": 0, "time_bonus": 0, "rarity": 0, "new_route": 0}
        total = max(0, sum(points.values()))

        optimal = self.graph.bfs_from(p.target_id).path(p.source_id) or []
        result = {
            "reached": reached,
            "hops": hops,
            "par": best,
            "old_par": p.par,
            "beat_par": beat,
            "seconds_left": round(left),
            "points": points,
            "score": total,
            "chain": [
                {
                    "artist_name": h.artist_name,
                    "track_name": h.track_name,
                    "popularity": h.popularity,
                    "rarity": r,
                }
                for h, r in zip(run.hops, rarity)
            ],
            "optimal": optimal,
            # Every equally short route, as a tree of songs (see DistanceTable.routes).
            "routes": self.graph.bfs_from(p.target_id).routes(p.source_id),
        }
        result["share"] = share_text(p, result)
        return result


def rarity_points(popularity: Optional[int]) -> int:
    """Up to 100 points for a song nobody streams, 0 for a smash hit."""
    pop = UNKNOWN_POPULARITY if popularity is None else min(100, max(0, popularity))
    return round(MAX_RARITY_PER_HOP * (100 - pop) / 100)


def share_text(p: Puzzle, result: Dict) -> str:
    label = "today's puzzle" if p.puzzle_id not in ("custom", "random") else p.puzzle_id
    head = f"Drake Number game ({label}) {p.source_name} \u2192 {p.target_name}"
    if not result["reached"]:
        return f"{head}\nDidn't make it this time. Best route: {p.par} steps."
    dots = "\U0001f7e2" * min(result["hops"], p.par or result["hops"]) + "\U0001f7e1" * max(
        0, result["hops"] - (p.par or result["hops"])
    )
    if result.get("beat_par"):
        was = f"was {p.par}" if p.par is not None else "we had none"
        return (
            f"{head}\n\U0001f3c6 {result['hops']} steps, a shorter route than we knew ({was})"
            f" \u00b7 {result['seconds_left']}s left \u00b7 {result['score']} pts"
        )
    return f"{head}\n{dots} {result['hops']} steps (best {p.par}) \u00b7 {result['seconds_left']}s left \u00b7 {result['score']} pts"
