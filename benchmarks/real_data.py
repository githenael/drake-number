"""How the live site's design compares with simpler ones, on the real data.

    curl -LO https://github.com/githenael/drake-number/releases/download/collaborations/collaborations.zip
    python benchmarks/real_data.py collaborations.zip

* memory: plain Python dictionaries vs. the site's flat arrays, for the same graph
* search: a plain breadth-first search vs. searching from both ends, for the same
  pairs of well-known artists, checking that both give the same distance
"""
import gc
import random
import statistics
import sys
import time
from pathlib import Path

from drake_number.world import World

PAIRS = 200


def rss_mb() -> float:
    """Memory this process is using now (Linux)."""
    for line in open("/proc/self/status"):
        if line.startswith("VmRSS"):
            return int(line.split()[1]) / 1024
    return 0.0


def as_dicts(w: World) -> dict:
    """{artist: {collaborator: song}}, numbered like the arrays, without names or ids."""
    out = {}
    for u in range(len(w)):
        lo, hi = w._offsets[u], w._offsets[u + 1]
        out[u] = dict(zip(w._targets[lo:hi], w._edge_songs[lo:hi]))
    return out


def one_way(graph: dict, s: int, t: int):
    """Breadth-first search from ``s`` until it reaches ``t``. Returns (distance, artists seen)."""
    seen, ring, steps = {s}, [s], 0
    while ring:
        if t in seen:
            return steps, len(seen)
        after = []
        for u in ring:
            for v in graph[u]:
                if v not in seen:
                    seen.add(v)
                    after.append(v)
        ring, steps = after, steps + 1
    return None, len(seen)


def timed(fn, *args):
    t = time.perf_counter()
    out = fn(*args)
    return out, (time.perf_counter() - t) * 1000


def main() -> None:
    w = World.from_file(Path(sys.argv[1]))
    print(f"{len(w):,} artists, {w.about['pairs']:,} pairs, export of {w.about['exported'][:10]}")

    gc.collect()
    before = rss_mb()
    graph = as_dicts(w)
    gc.collect()
    dicts = rss_mb() - before
    arrays = sum(len(a) * a.itemsize for a in (w._offsets, w._targets, w._edge_songs, w._edge_counts)) / 1024 ** 2
    print(f"memory for the graph: {dicts:.0f} MB as dictionaries, {arrays:.0f} MB as arrays ({dicts / arrays:.0f}x less)")

    famous = sorted(range(len(w)), key=w.known, reverse=True)[:5000]
    rng = random.Random(7)
    plain, both, seen = [], [], []
    for _ in range(PAIRS):
        s, t = rng.sample(famous, 2)
        (steps, touched), slow = timed(one_way, graph, s, t)
        found, fast = timed(w.routes, s, t)
        assert steps == (len(found.levels) if found else None), "the two searches disagree"
        plain.append(slow)
        both.append(fast)
        seen.append(touched)
    a, b = statistics.median(plain), statistics.median(both)
    print(f"search, {PAIRS} pairs of well-known artists, same distance every time:")
    print(f"  one end:   {a:.1f} ms typical, {max(plain):.0f} ms slowest, sees {statistics.median(seen):,.0f} artists")
    print(f"  both ends: {b:.2f} ms typical, {max(both):.0f} ms slowest, and finds every shortest route ({a / b:.0f}x faster)")


if __name__ == "__main__":
    main()
