"""The site's first graph, on a synthetic collaboration network.

The site has moved on (see ``src/drake_number/world.py`` and ``real_data.py`` here).
This keeps the first design and its numbers reproducible.

Builds a preferential-attachment graph (a few artists collaborate with
everyone, most with a handful, like real features), then compares:

* memory: dict-of-dicts neighbor maps vs. the CSR ArtistGraph
* search work: one-directional BFS vs. bidirectional BFS (nodes expanded)
* query time: live bidirectional search vs. a precomputed distance table

Run: python benchmarks/first_design.py [n_artists]
"""
from __future__ import annotations

import random
import sys
import time
import tracemalloc
from array import array
from bisect import bisect_left
from collections import deque
from dataclasses import dataclass
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

NeighborMap = Dict[str, Dict[str, Dict[str, Any]]]


class ArtistGraph:
    """Immutable undirected collaboration graph in CSR form."""

    def __init__(
        self,
        ids: List[str],
        names: List[str],
        offsets: array,
        targets: array,
        edge_tracks: array,
        track_names: List[str],
        track_ids: Optional[List[str]] = None,
    ):
        self._ids = ids
        self._index = {aid: i for i, aid in enumerate(ids)}
        self._names = names
        self._offsets = offsets  # len = n + 1
        self._targets = targets  # len = 2 * undirected edges
        self._edge_tracks = edge_tracks  # parallel to targets: index into track_names
        self._track_names = track_names
        self._track_ids = track_ids or [""] * len(track_names)

    # ----- construction ------------------------------------------------------
    @classmethod
    def from_neighbor_maps(cls, neighbor_maps: NeighborMap) -> "ArtistGraph":
        """Build from ``{artist_id: {neighbor_id: {track_name, neighbor_name, ...}}}``."""
        index: Dict[str, int] = {}
        ids: List[str] = []
        names: List[str] = []

        def intern(aid: str, name: Optional[str] = None) -> int:
            i = index.get(aid)
            if i is None:
                i = index[aid] = len(ids)
                ids.append(aid)
                names.append(name or aid)
            elif name and names[i] == aid:
                names[i] = name
            return i

        track_index: Dict[str, int] = {}
        track_names: List[str] = []
        track_ids: List[str] = []
        # Deduplicate undirected edges: (min, max) -> track index.
        edges: Dict[Tuple[int, int], int] = {}
        for aid, neighbors in neighbor_maps.items():
            u = intern(aid)
            for nid, info in neighbors.items():
                v = intern(nid, info.get("neighbor_name"))
                if u == v:
                    continue
                key = (u, v) if u < v else (v, u)
                if key in edges:
                    continue
                tname = info.get("track_name", "") or ""
                tid = info.get("track_id", "") or ""
                tkey = tid or tname
                t = track_index.get(tkey)
                if t is None:
                    t = track_index[tkey] = len(track_names)
                    track_names.append(tname)
                    track_ids.append(tid)
                edges[key] = t

        n = len(ids)
        degree = [0] * n
        for u, v in edges:
            degree[u] += 1
            degree[v] += 1
        offsets = array("l", [0] * (n + 1))
        for i in range(n):
            offsets[i + 1] = offsets[i] + degree[i]
        targets = array("l", [0] * offsets[n])
        edge_tracks = array("l", [0] * offsets[n])
        cursor = list(offsets[:n])
        for (u, v), t in edges.items():
            for a, b in ((u, v), (v, u)):
                pos = cursor[a]
                targets[pos] = b
                edge_tracks[pos] = t
                cursor[a] += 1
        # Sort each artist's neighbor slice so edge lookups are a binary search.
        for v in range(n):
            lo, hi = offsets[v], offsets[v + 1]
            if hi - lo > 1:
                pairs = sorted(zip(targets[lo:hi], edge_tracks[lo:hi]))
                targets[lo:hi] = array("l", (p[0] for p in pairs))
                edge_tracks[lo:hi] = array("l", (p[1] for p in pairs))
        return cls(ids, names, offsets, targets, edge_tracks, track_names, track_ids)

    # ----- queries -----------------------------------------------------------
    def __len__(self) -> int:
        return len(self._ids)

    @property
    def edge_count(self) -> int:
        return len(self._targets) // 2

    def __contains__(self, artist_id: str) -> bool:
        return artist_id in self._index

    def index_of(self, artist_id: str) -> Optional[int]:
        return self._index.get(artist_id)

    def neighbors(self, v: int) -> Iterable[int]:
        return self._targets[self._offsets[v] : self._offsets[v + 1]]

    def degree(self, v: int) -> int:
        return self._offsets[v + 1] - self._offsets[v]

    def artist_id(self, v: int) -> str:
        return self._ids[v]

    def name(self, v: int) -> str:
        return self._names[v]

    def edge(self, u: int, v: int) -> Optional[int]:
        """Position of edge u-v in the CSR arrays, or None: O(log degree(u))."""
        lo, hi = self._offsets[u], self._offsets[u + 1]
        pos = bisect_left(self._targets, v, lo, hi)
        if pos < hi and self._targets[pos] == v:
            return pos
        return None

    def edge_track(self, pos: int) -> Tuple[str, str]:
        """(track_id, track_name) of the collaboration stored at CSR position ``pos``."""
        t = self._edge_tracks[pos]
        return self._track_ids[t], self._track_names[t]

    def neighbor_positions(self, v: int) -> range:
        return range(self._offsets[v], self._offsets[v + 1])

    def bfs_from(self, source_id: str) -> "DistanceTable":
        """Single-source BFS over the whole graph: O(V + E)."""
        s = self._index.get(source_id)
        n = len(self._ids)
        dist = array("l", [-1] * n)
        parent = array("l", [-1] * n)
        parent_edge = array("l", [-1] * n)  # index into targets/edge_tracks
        if s is None:
            return DistanceTable(self, source_id, dist, parent, parent_edge)
        dist[s] = 0
        queue = array("l", [s])  # array as a queue: append-only, read by a head pointer
        head = 0
        offsets, targets = self._offsets, self._targets
        while head < len(queue):
            u = queue[head]
            head += 1
            du = dist[u] + 1
            for pos in range(offsets[u], offsets[u + 1]):
                v = targets[pos]
                if dist[v] == -1:
                    dist[v] = du
                    parent[v] = u
                    parent_edge[v] = pos
                    queue.append(v)
        return DistanceTable(self, source_id, dist, parent, parent_edge)


@dataclass(frozen=True)
class DistanceTable:
    """Every artist's distance to one source, plus parent pointers for paths."""

    graph: ArtistGraph
    source_id: str
    dist: array
    parent: array
    parent_edge: array

    def distance(self, artist_id: str) -> Optional[int]:
        """O(1): hops to the source, or None if unknown or unreachable."""
        v = self.graph.index_of(artist_id)
        if v is None or self.dist[v] < 0:
            return None
        return self.dist[v]

    def path(self, artist_id: str) -> Optional[List[Dict[str, str]]]:
        """O(d) walk up the parent pointers."""
        g = self.graph
        v = g.index_of(artist_id)
        if v is None or self.dist[v] < 0:
            return None
        steps: List[Dict[str, str]] = []
        while self.parent[v] != -1:
            p, pos = self.parent[v], self.parent_edge[v]
            t = g._edge_tracks[pos]
            steps.append(
                {
                    "artist_name": g._names[v],
                    "via_track_name": g._track_names[t],
                    "next_artist_name": g._names[p],
                    "track_id": g._track_ids[t],
                    "artist_id": g.artist_id(v),
                    "next_artist_id": g.artist_id(p),
                }
            )
            v = p
        return steps

    def histogram(self) -> Dict[int, int]:
        """How many artists sit at each distance (unreachable ones excluded)."""
        out: Dict[int, int] = {}
        for d in self.dist:
            if d >= 0:
                out[d] = out.get(d, 0) + 1
        return dict(sorted(out.items()))


def shortest_path(
    source_artist_id: str,
    target_artist_id: str,
    max_depth: int,
    max_nodes: int,
    get_neighbors: Callable[[str], Dict[str, Dict[str, str]]],
) -> Tuple[Optional[List[Dict[str, str]]], Dict[str, int]]:
    """The first search: ask for each artist's collaborators while searching from both ends."""
    if source_artist_id == target_artist_id:
        return [], {"nodes_visited": 1, "nodes_expanded": 0}

    # Level-synchronous bidirectional BFS.
    #
    # Each side keeps a parent map (for path reconstruction) and a distance map.
    # On every round we expand ONE WHOLE LEVEL of the smaller frontier, and only
    # after the level is finished do we pick the meeting point with the
    # smallest total distance. Stopping at the first meeting while expanding
    # node-by-node (the old approach) can return a longer path than necessary;
    # finishing the level is what makes the result a true shortest path.
    parents: Tuple[Dict[str, Tuple[str, str, str]], Dict[str, Tuple[str, str, str]]] = (
        {source_artist_id: (source_artist_id, "", "")},  # forward: artist -> (prev, track_id, track_name)
        {target_artist_id: (target_artist_id, "", "")},  # backward
    )
    dist: Tuple[Dict[str, int], Dict[str, int]] = (
        {source_artist_id: 0},
        {target_artist_id: 0},
    )
    frontiers: List[List[str]] = [[source_artist_id], [target_artist_id]]
    depths = [0, 0]
    nodes_expanded = 0
    best_meeting: Optional[str] = None
    best_length = float("inf")

    def _out_of_budget() -> bool:
        return nodes_expanded >= max_nodes

    def _stats() -> Dict[str, int]:
        return {
            "nodes_visited": len(parents[0]) + len(parents[1]),
            "nodes_expanded": nodes_expanded,
        }

    while frontiers[0] and frontiers[1]:
        # Every path found by the next expansion has length depths[0] + depths[1] + 1.
        if depths[0] + depths[1] + 1 > max_depth:
            break

        side = 0 if len(frontiers[0]) <= len(frontiers[1]) else 1
        other = 1 - side
        visited, other_visited = parents[side], parents[other]
        next_frontier: List[str] = []

        for current_id in frontiers[side]:
            if _out_of_budget():
                break
            neighbors = get_neighbors(current_id)
            nodes_expanded += 1

            for neighbor_id, edge_info in (neighbors or {}).items():
                if neighbor_id in visited:
                    continue
                visited[neighbor_id] = (
                    current_id,
                    edge_info.get("track_id", ""),
                    edge_info.get("track_name", ""),
                )
                dist[side][neighbor_id] = depths[side] + 1
                next_frontier.append(neighbor_id)
                if neighbor_id in other_visited:
                    length = depths[side] + 1 + dist[other][neighbor_id]
                    if length < best_length:
                        best_meeting, best_length = neighbor_id, length

        frontiers[side] = next_frontier
        depths[side] += 1

        if best_meeting is not None or _out_of_budget():
            break

    if best_meeting is None or best_length > max_depth:
        return None, _stats()

    return _reconstruct_path(best_meeting, parents[0], parents[1]), _stats()


def _reconstruct_path(
    meeting_point: str,
    visited_forward: Dict[str, Tuple[str, str, str]],
    visited_backward: Dict[str, Tuple[str, str, str]],
) -> List[Dict[str, str]]:
    """The path from source to target, given where the two searches met."""
    # Build path from source to meeting point
    path_forward: List[Tuple[str, str, str, str]] = []  # (artist_id, track_id, track_name, next_artist_id)
    current = meeting_point
    
    while current in visited_forward:
        prev, track_id, track_name = visited_forward[current]
        if prev == current:  # Reached source
            break
        path_forward.insert(0, (prev, track_id, track_name, current))
        current = prev

    # Build path from meeting point to target
    path_backward: List[Tuple[str, str, str, str]] = []
    current = meeting_point
    
    while current in visited_backward:
        prev, track_id, track_name = visited_backward[current]
        if prev == current:  # Reached target
            break
        # For backward path, we need to reverse the direction
        path_backward.append((current, track_id, track_name, prev))
        current = prev

    # Combine paths
    full_path = path_forward + path_backward

    # Convert to result format with names
    result: List[Dict[str, str]] = []
    for aid, track_id, via_track, next_aid in full_path:
        result.append(
            {
                "artist_name": aid,
                "via_track_name": via_track,
                "next_artist_name": next_aid,
                "track_id": track_id,
            }
        )

    return result


def build_maps(n, m=3, seed=1):
    rng = random.Random(seed)
    maps = {f"artist{i}": {} for i in range(n)}
    ends = []  # every edge endpoint once: sampling from it is preferential attachment
    for i in range(n):
        a = f"artist{i}"
        picks = set()
        while ends and len(picks) < min(m, i):
            picks.add(rng.choice(ends))
        for b in sorted(picks):  # the same graph every run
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
    t0 = time.perf_counter()
    stats = [
        shortest_path(s, t, max_depth=50, max_nodes=10**7, get_neighbors=maps.__getitem__)[1]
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
