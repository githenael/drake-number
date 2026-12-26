"""Six Degrees game: connect two artists through songs, against the clock.

Pure game rules over a ``World`` (no web framework, no network), so every rule
can be tested:

* **Puzzles.** The daily puzzle comes from the date (a SHA-256 of it seeds the
  random numbers), so everyone gets the same pair and nothing has to be stored.
  Both ends come from a list of well-known artists, 2 to 4 songs apart. ``par``
  is the true shortest route.

* **Guesses.** Only the current artist's collaborators count: find who the
  player means, then look the pair up (a binary search in one artist's list).

* **Runs live on the server.** ``start`` returns a run id. The server keeps the
  start time and the chain, so the time limit and the score can't be faked.
  Runs are in a bounded LRU (an ``OrderedDict``), oldest dropped first.

* **Score.** Reaching the target is worth 1000. Each song over par costs 200.
  Unused time is worth up to 300. Each step adds up to 100 for lesser-known
  artists, so a deep cut beats the radio hit.
"""
from __future__ import annotations

import hashlib
import itertools
import os
import random
import secrets
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Iterable, List, Optional

from .musicbrainz import plain
from .world import World

TIME_LIMIT_SECONDS = int(os.getenv("GAME_TIME_LIMIT_SECONDS", "90"))
BASE_POINTS = 1000
EXTRA_HOP_PENALTY = 200
MAX_TIME_BONUS = 300
MAX_RARITY_PER_HOP = 100
UNKNOWN_POPULARITY = 50
MAX_RUNS = 5000

# Names people type that MusicBrainz may not list -> how the artist is listed.
OTHER_NAMES = {
    "kanye": "ye", "kanyewest": "ye",
    "pdiddy": "diddy", "puffdaddy": "diddy",
    "hova": "jayz", "champagnepapi": "drake", "badgalriri": "rihanna", "abel": "theweeknd",
}


@dataclass(frozen=True)
class Puzzle:
    puzzle_id: str
    source_id: str
    source_name: str
    target_id: str
    target_name: str
    par: int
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

    @property
    def current_id(self) -> str:
        return self.hops[-1].artist_id if self.hops else self.puzzle.source_id


class GameError(ValueError):
    pass


class Game:
    def __init__(
        self,
        world: World,
        *,
        pool: Optional[Iterable[str]] = None,
        song_popularity: Optional[Callable[[str], Optional[int]]] = None,
        clock: Callable[[], float] = time.monotonic,
        previous: Optional["Game"] = None,
    ):
        """``pool``: ids of artists puzzles may start and end on. ``previous``: carry its games over."""
        self.world = world
        self._song_popularity = song_popularity
        self._clock = clock
        self._runs: "OrderedDict[str, Run]" = previous._runs if previous else OrderedDict()
        # Kept for the day, so new songs can't change today's puzzle.
        self._daily: Dict[str, Puzzle] = previous._daily if previous else {}
        ids = pool if pool is not None else (world.id(i) for i in range(len(world)))
        found = {world.index(i) for i in ids} - {None}
        self.pool: List[int] = sorted((i for i in found if world.degree(i)), key=world.id)

    # ----- puzzles -----
    def daily(self, date: str) -> Puzzle:
        """Same pair for everyone on ``date`` (YYYY-MM-DD)."""
        if date not in self._daily:
            seed = int.from_bytes(hashlib.sha256(f"drake-number:{date}".encode()).digest()[:8], "big")
            puzzle = self._random_pair(random.Random(seed), puzzle_id=date)
            self._daily.clear()
            self._daily[date] = puzzle
        return self._daily[date]

    def random_puzzle(self) -> Puzzle:
        return self._random_pair(random.Random(secrets.randbits(64)), puzzle_id="random")

    def custom(self, source_id: str, target_id: str) -> Puzzle:
        w = self.world
        s, t = w.index(source_id), w.index(target_id)
        if s is None or t is None:
            raise GameError("One of those artists isn't in the game. Try someone else.")
        if s == t:
            raise GameError("Pick two different artists.")
        together = w.edge(s, t)
        if together:
            raise GameError(
                f"{w.name(s)} and {w.name(t)} already have a song together: \u201c{together.song}\u201d. "
                "Pick two artists who don't."
            )
        par = w.distance(s, t)
        if par is None:
            raise GameError(f"No chain of songs connects {w.name(s)} and {w.name(t)}. Pick two others.")
        return self._puzzle("custom", s, t, par)

    def _puzzle(self, puzzle_id: str, s: int, t: int, par: int) -> Puzzle:
        w = self.world
        return Puzzle(puzzle_id, w.id(s), w.name(s), w.id(t), w.name(t), par)

    def _random_pair(self, rng: random.Random, puzzle_id: str) -> Puzzle:
        """Two artists from the pool, 2 to 4 songs apart.

        Most famous pairs are two apart, so half the time only 3 or 4 will do.
        """
        if len(self.pool) < 2:
            raise GameError("There aren't enough artists in the game yet.")
        longer = rng.random() < 0.5
        spare = None
        for _ in range(200):
            s, t = rng.sample(self.pool, 2)
            apart = self.world.distance(s, t)
            if apart in (3, 4) or (apart == 2 and not longer):
                return self._puzzle(puzzle_id, s, t, apart)
            if apart == 2 and spare is None:
                spare = (s, t)
        if spare:
            return self._puzzle(puzzle_id, *spare, 2)
        for s, t in itertools.combinations(self.pool, 2):  # small worlds: anyone without a song together
            apart = self.world.distance(s, t)
            if apart and apart > 1:
                return self._puzzle(puzzle_id, s, t, apart)
        raise GameError("There aren't enough artists in the game yet.")

    # ----- who do they mean? -----
    def suggest(self, prefix: str, limit: int = 8) -> List[Dict[str, str]]:
        """Artists for what a player has typed so far, likeliest first."""
        w, key = self.world, plain(prefix)
        found = w.find(prefix, limit)
        if len(key) >= 3:
            found += [i for other, listed in OTHER_NAMES.items() if other.startswith(key) for i in w.find_exact(listed)[:1]]
        return [{"id": w.id(i), "name": w.name(i), "note": w.note(i)} for i in list(dict.fromkeys(found))[:limit]]

    def _named(self, text: str) -> List[int]:
        """Everyone who goes by exactly this name."""
        return self.world.find_exact(OTHER_NAMES.get(plain(text), text)) or self.world.find_exact(text)

    def resolve_artist(self, text: str) -> str:
        """An artist's id, from an id or whatever a player typed."""
        text = (text or "").strip()
        if not text:
            raise GameError("Type a start artist and an end artist.")
        w = self.world
        i = w.index(text)
        if i is None:
            i = next(iter(self._named(text) or w.find(text, 1)), None)
        if i is None:
            raise GameError(f"{text} isn't in the game. Try someone else.")
        return w.id(i)

    def _partner(self, u: int, guess: str) -> Optional[int]:
        """The artist a player means, if they have a song with ``u``."""
        w = self.world
        direct = w.index(guess)  # picked from the list
        if direct is not None:
            return direct if w.edge(u, direct) else None
        likely = self._named(guess)
        if len(plain(guess)) > 4:  # part of a longer name, or one letter off
            likely = likely + w.find(guess, 5)
        return next((i for i in likely if w.edge(u, i)), None)

    # ----- runs -----
    def start(self, puzzle: Puzzle) -> Run:
        run = Run(secrets.token_urlsafe(9), puzzle, self._clock())
        self._runs[run.run_id] = run
        while len(self._runs) > MAX_RUNS:
            self._runs.popitem(last=False)
        return run

    def get_run(self, run_id: str) -> Run:
        run = self._runs.get(run_id)
        if run is None:
            raise GameError("That game expired. Tap Play again.")
        self._runs.move_to_end(run_id)
        return run

    def seconds_left(self, run: Run) -> float:
        return max(0.0, run.puzzle.time_limit - (self._clock() - run.started_at))

    def guess(self, run_id: str, guess: str) -> List[Hop]:
        """Add the next artist, if they share a song with the current one. Returns the steps added."""
        run = self.get_run(run_id)
        if run.finished:
            raise GameError("This game is over. Tap Play again.")
        if self.seconds_left(run) <= 0:
            run.finished = True
            raise GameError("Time's up!")
        w = self.world
        u, target = w.index(run.current_id), w.index(run.puzzle.target_id)
        if u is None or target is None:  # an artist was taken out of newer data mid-game
            raise GameError("That game expired. Tap Play again.")
        v = self._partner(u, guess)
        if v is None:
            who = w.index(guess)
            raise GameError(f"No song found with {w.name(u)} and {w.name(who) if who is not None else guess.strip()}. "
                            "Try someone else.")
        added = [self._hop(u, v)]
        # One step away: the last song is a given, so fill it in instead of making
        # the player type the end artist's name.
        if v != target and w.edge(v, target):
            added.append(self._hop(v, target))
        run.hops += added
        run.finished = run.hops[-1].artist_id == w.id(target)
        return added

    def _hop(self, u: int, v: int) -> Hop:
        w = self.world
        song = w.edge(u, v)
        assert song is not None
        if self._song_popularity:
            known = self._song_popularity(song.song_id)
        else:
            known = min(w.fame(u), w.fame(v))
        return Hop(w.id(v), w.name(v), song.song_id, song.song, known)

    def undo(self, run_id: str) -> None:
        run = self.get_run(run_id)
        if run.hops and not run.finished:
            run.hops.pop()

    def finish(self, run_id: str) -> Dict[str, Any]:
        run = self.get_run(run_id)
        run.finished = True
        return self.score(run)

    # ----- scoring -----
    def score(self, run: Run) -> Dict[str, Any]:
        p, w = run.puzzle, self.world
        reached = bool(run.hops) and run.hops[-1].artist_id == p.target_id
        hops = len(run.hops)
        left = self.seconds_left(run)
        rarity = [rarity_points(h.popularity) for h in run.hops]
        points = {"base": 0, "extra_hops": 0, "time_bonus": 0, "rarity": 0}
        if reached:
            points = {
                "base": BASE_POINTS,
                "extra_hops": -EXTRA_HOP_PENALTY * max(0, hops - p.par),
                "time_bonus": round(MAX_TIME_BONUS * left / p.time_limit),
                "rarity": sum(rarity),
            }
        s, t = w.index(p.source_id), w.index(p.target_id)
        found = w.routes(s, t) if s is not None and t is not None else None
        best = w.draw(found) if found else None
        result = {
            "reached": reached,
            "hops": hops,
            "par": p.par,
            "seconds_left": round(left),
            "points": points,
            "score": max(0, sum(points.values())),
            "chain": [
                {"artist_name": h.artist_name, "track_name": h.track_name, "popularity": h.popularity, "rarity": r}
                for h, r in zip(run.hops, rarity)
            ],
            "optimal": best["path"] if best else [],
            "routes": best,  # every equally short route, as a map of songs
        }
        result["share"] = share_text(p, result)
        return result


def rarity_points(popularity: Optional[int]) -> int:
    """Up to 100 points for a step nobody knows, 0 for two household names."""
    known = UNKNOWN_POPULARITY if popularity is None else min(100, max(0, popularity))
    return round(MAX_RARITY_PER_HOP * (100 - known) / 100)


def share_text(p: Puzzle, result: Dict[str, Any]) -> str:
    label = "today's puzzle" if p.puzzle_id not in ("custom", "random") else p.puzzle_id
    head = f"Drake Number game ({label}) {p.source_name} \u2192 {p.target_name}"
    if not result["reached"]:
        return f"{head}\nDidn't make it this time. Best route: {p.par} steps."
    dots = "\U0001f7e2" * min(result["hops"], p.par) + "\U0001f7e1" * max(0, result["hops"] - p.par)
    return f"{head}\n{dots} {result['hops']} steps (best {p.par}) \u00b7 {result['seconds_left']}s left \u00b7 {result['score']} pts"
