"""Benchmark the graph structures on a synthetic collaboration network.

Builds a preferential-attachment graph (a few artists collaborate with
everyone, most with a handful, like real features), then compares:

* memory: dict-of-dicts neighbor maps vs. the CSR ArtistGraph
* search work: one-directional BFS vs. bidirectional BFS (nodes expanded)
* query time: live bidirectional search vs. a precomputed distance table

Run: python scripts/bench_graph.py [n_artists]
"""
import random
import sys
import time
import tracemalloc
from collections import deque
from unittest.mock import patch

from drake_number.bfs import shortest_path
from drake_number.graph import ArtistGraph


def build_maps(n, m=3, seed=1):
    rng = random.Random(seed)
    maps = {f"artist{i}": {} for i in range(n)}
    ends = []  # every edge endpoint once: sampling from it is preferential attachment
    for i in range(n):
        a = f"artist{i}"
        picks = set()
        while ends and len(picks) < min(m, i):
            picks.add(rng.choice(ends))
        for b in picks:
            info = {"track_id": f"t{i}-{b}", "track_name": f"song {i}", "neighbor_name": b}
            maps[a][b] = info
            maps[b][a] = {**info, "neighbor_name": a}
            ends += [a, b]
        if not picks:
            ends.append(a)
    return maps


def deep_alloc(fn):
    tracemalloc.start()
    obj = fn()
    size, _ = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return obj, size


def one_way_bfs_expanded(maps, s, t):
    seen, q, expanded = {s}, deque([s]), 0
    while q:
        u = q.popleft()
        expanded += 1
        if u == t:
            return expanded
        for v in maps[u]:
            if v not in seen:
                seen.add(v)
                q.append(v)
    return expanded


def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 50_000
    maps, maps_bytes = deep_alloc(lambda: build_maps(n))
    graph, graph_bytes = deep_alloc(lambda: ArtistGraph.from_neighbor_maps(maps))
    print(f"{n:,} artists, {graph.edge_count:,} collaborations")
    print(f"memory: dict-of-dicts {maps_bytes / 1e6:.1f} MB vs CSR graph {graph_bytes / 1e6:.1f} MB")

    rng = random.Random(7)
    target = "artist0"  # the earliest, best-connected artist plays "Drake"
    pairs = [(f"artist{rng.randrange(n)}", target) for _ in range(200)]

    one_way = sum(one_way_bfs_expanded(maps, s, t) for s, t in pairs) / len(pairs)
    with patch("drake_number.bfs.get_artist", side_effect=lambda a: {"name": a}), patch(
        "drake_number.path_refinement.refine_path", side_effect=lambda p, *a, **k: p
    ):
        t0 = time.perf_counter()
        stats = [
            shortest_path(s, t, max_depth=50, max_nodes=10**7, get_neighbors_fn=maps.__getitem__)[1]
            for s, t in pairs
        ]
        live_ms = (time.perf_counter() - t0) / len(pairs) * 1000
    two_way = sum(st["nodes_expanded"] for st in stats) / len(stats)
    print(f"nodes expanded per query: one-way BFS {one_way:,.0f} vs bidirectional {two_way:,.0f}")

    t0 = time.perf_counter()
    table = graph.bfs_from(target)
    build_ms = (time.perf_counter() - t0) * 1000
    t0 = time.perf_counter()
    for s, _ in pairs:
        table.distance(s)
        table.path(s)
    lookup_us = (time.perf_counter() - t0) / len(pairs) * 1e6
    print(
        f"query time: live bidirectional search {live_ms:.2f} ms vs "
        f"precomputed lookup {lookup_us:.1f} us (table built once in {build_ms:.0f} ms)"
    )
    print(f"distance histogram: {table.histogram()}")


if __name__ == "__main__":
    main()
