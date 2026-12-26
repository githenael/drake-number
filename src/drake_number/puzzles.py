"""The game's daily puzzles, written down ahead of time in ``data/puzzles.txt``.

A list instead of a formula, because the past ones stay playable: new songs in
the data mustn't change what last Tuesday's puzzle was. It also means someone
can read the list and swap a dull pair for a better one.

To add more days, up to and including a date, from a file the build made::

    python -m drake_number.puzzles collaborations.zip 2028-12-31

It pairs artists from ``data/puzzle_artists.txt`` by these rules: two different
scenes, 2 to 4 songs apart (mostly 3), more than one way to get there, and the
likeliest way goes through people players have heard of. Nobody comes back
within ``REST_DAYS``, and no pair comes twice.
"""
from __future__ import annotations

import random
import sys
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Dict, List, NamedTuple, Optional, Tuple

DATA = Path(__file__).with_name("data")
REST_DAYS = 21
WELL_KNOWN = 85  # fame, 0 to 100, of everyone on the likeliest route
APART = {3: 0.67, 2: 0.29, 4: 0.04}  # how often two artists should be this many songs apart


class Artist(NamedTuple):
    name: str  # as people write it, which isn't always how MusicBrainz lists it
    id: str
    scene: str


Pair = Tuple[Artist, Artist]


def _lines(file: str) -> List[List[str]]:
    text = (DATA / file).read_text(encoding="utf-8")
    return [line.split(" | ") for line in text.splitlines() if line.strip() and not line.startswith("#")]


@lru_cache(maxsize=1)
def artists() -> Dict[str, Artist]:
    return {name: Artist(name, id, scene) for scene, name, id in _lines("puzzle_artists.txt")}


@lru_cache(maxsize=1)
def written() -> Dict[str, Pair]:
    """Every puzzle on the list, by its date (YYYY-MM-DD)."""
    who = artists()
    return {day: (who[a], who[b]) for day, a, b in _lines("puzzles.txt")}


def more(world, until: date, seed: Optional[int] = None) -> List[Tuple[str, str, str]]:
    """New puzzles for the days after the list ends."""
    done = written()
    day = date.fromisoformat(max(done)) + timedelta(1)
    rng = random.Random(seed if seed is not None else day.toordinal())
    index = {a: i for a in artists().values() if (i := world.index(a.id)) is not None and world.degree(i)}
    last: Dict[Artist, date] = {}
    uses = {a: 0 for a in index}
    for d, pair in sorted(done.items()):
        for a in pair:
            last[a] = date.fromisoformat(d)
            uses[a] = uses.get(a, 0) + 1
    pairs = {frozenset(p) for p in done.values()}
    scenes = frozenset(a.scene for a in done[max(done)])

    def good(a: Artist, b: Artist, apart: int) -> bool:
        if a.scene == b.scene or frozenset((a, b)) in pairs or frozenset((a.scene, b.scene)) == scenes:
            return False
        if world.distance(index[a], index[b]) != apart:
            return False
        best = world.draw(world.routes(index[a], index[b]))
        between = [world.index(step["next_artist_id"]) for step in best["path"][:-1]]
        return best["route_count"] > 1 and min(world.fame(i) for i in between) >= WELL_KNOWN

    out = []
    while day <= until:
        rested = [a for a in index if (day - last.get(a, date.min)).days > REST_DAYS]
        rested.sort(key=lambda a: (uses[a], rng.random()))  # whoever has been on least goes first
        apart = rng.choices(list(APART), list(APART.values()))[0]
        a, b = next((a, b) for k in (apart, 3, 2, 4) for a in rested[:40]
                    for b in rng.sample(rested, len(rested)) if a != b and good(a, b, k))
        if rng.random() < 0.5:
            a, b = b, a
        out.append((day.isoformat(), a.name, b.name))
        pairs.add(frozenset((a, b)))
        scenes = frozenset((a.scene, b.scene))
        for x in (a, b):
            last[x] = day
            uses[x] += 1
        day += timedelta(1)
    return out


if __name__ == "__main__":
    from .world import World

    new = more(World.from_file(sys.argv[1]), date.fromisoformat(sys.argv[2]))
    with open(DATA / "puzzles.txt", "a", encoding="utf-8") as f:
        f.writelines(" | ".join(puzzle) + "\n" for puzzle in new)
    print(f"added {len(new)} puzzles")
