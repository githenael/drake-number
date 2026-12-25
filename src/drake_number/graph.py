"""In-memory collaboration graph: interned ids + CSR adjacency + precomputed distances.

The live search (``bfs.py``) fetches neighbors on demand, which is the right
call when the graph lives behind a rate-limited API. But every artist we've
ever expanded is already in the neighbor cache, so we can also load that part
of the graph into memory and answer some questions without any API calls.

Data-structure choices, and why:

* **Interning (str -> int).** Spotify ids are 22-character strings. Mapping each
  to a dense integer once means every later structure is arrays of small ints:
  cheaper to store, faster to hash and compare, and indexable by position.

* **CSR adjacency (compressed sparse row).** Instead of ``dict[str, dict[str, ...]]``
  (one hash table per artist), all edges live in one flat ``targets`` array
  sorted by source, and ``offsets[v]:offsets[v+1]`` is artist ``v``'s neighbor
  slice. Neighbor iteration is a contiguous scan and memory is ~2 ints per
  edge instead of a dict entry per edge (see ``scripts/bench_graph.py``).

* **Symmetric edges.** A collaboration is mutual, but the cache can be
  lopsided (A's capped track list may show B while B's doesn't show A). The
  graph stores both directions so either side's data is enough.

* **Precomputed single-source BFS ("Drake numbers").** One BFS from the target
  artist fills ``dist`` and ``parent`` arrays for every reachable artist. After
  that, "what's X's Drake number?" is an O(1) array read and the path is O(d)
  parent hops, versus a fresh bidirectional search per query. The trade-off is
  staleness: the table only knows what the cache knew when it was built.
"""
from __future__ import annotations

from array import array
from bisect import bisect_left
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

NeighborMap = Mapping[str, Mapping[str, Mapping[str, Any]]]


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
        """O(d) walk up the parent pointers, in the same shape as ``bfs.shortest_path``."""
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

    def routes(self, source_id: str, max_songs_per_step: int = 6) -> Optional[Dict[str, Any]]:
        """Every shortest route from ``source_id`` to this table's target, as a layered DAG.

        A song (edge u-v) is on some shortest route exactly when
        dist[v] == dist[u] - 1 and u is reachable from the source along such
        edges. Walking forward from the source one distance level at a time
        collects them all in O(edges on those levels), and a DP counts the
        routes without listing them (the count can grow exponentially).

        To keep the tree readable, each step shows at most ``max_songs_per_step``
        songs, preferring well-connected artists, but every song kept on one step
        keeps at least one continuation on the next, so no branch dead-ends.
        """
        g = self.graph
        s = g.index_of(source_id)
        if s is None or self.dist[s] < 0:
            return None
        if self.dist[s] == 0:
            return {"steps": 0, "route_count": 1, "artists": {}, "songs": [], "links": [], "truncated": False}
        dist = self.dist
        root = g.index_of(self.source_id)  # the table was built from the route's end

        # Downhill edges, level by level, from the source only.
        levels: List[List[Tuple[int, int, int]]] = []  # (u, v, pos)
        frontier = [s]
        while frontier and dist[frontier[0]] > 0:
            step: List[Tuple[int, int, int]] = []
            nxt: Dict[int, None] = {}
            for u in frontier:
                for pos in g.neighbor_positions(u):
                    v = g._targets[pos]
                    if dist[v] == dist[u] - 1:
                        step.append((u, v, pos))
                        nxt[v] = None
            levels.append(step)
            frontier = list(nxt)

        # Number of shortest routes from each artist to the target (DP from the end).
        ways: Dict[int, int] = {root: 1}
        for step in reversed(levels):
            for u, v, _ in step:
                ways[u] = ways.get(u, 0) + ways.get(v, 0)
        route_count = ways.get(s, 0)

        # Keep a readable subset: start from the source; on each step keep one
        # song per artist we're standing on, then fill up with the most connected.
        kept: List[List[Tuple[int, int, int]]] = []
        truncated = False
        standing = {s}
        order: Dict[int, int] = {s: 0}
        for step in levels:
            options = [e for e in step if e[0] in standing]
            options.sort(key=lambda e: (-ways.get(e[1], 0), -g.degree(e[1]), g._names[e[1]]))
            chosen: List[Tuple[int, int, int]] = []
            seen_u: set = set()
            for e in options:  # one continuation for every artist we stand on
                if e[0] not in seen_u:
                    chosen.append(e)
                    seen_u.add(e[0])
            for e in options:
                if len(chosen) >= max(max_songs_per_step, len(seen_u)):
                    break
                if e not in chosen:
                    chosen.append(e)
            truncated = truncated or len(chosen) < len(options)
            # Order each row under the row above it so the drawn lines don't cross.
            chosen.sort(key=lambda e: (order.get(e[0], 0), -g.degree(e[1]), g._names[e[1]]))
            kept.append(chosen)
            standing = {v for _, v, _ in chosen}
            order = {}
            for _, v, _ in chosen:
                order.setdefault(v, len(order))

        artists: Dict[str, str] = {}
        songs: List[Dict[str, Any]] = []
        song_ids: List[List[str]] = []
        for i, step in enumerate(kept):
            ids = []
            for u, v, pos in step:
                track_id, track_name = g.edge_track(pos)
                sid = f"{i}:{g._ids[u]}:{g._ids[v]}"
                artists[g._ids[u]] = g._names[u]
                artists[g._ids[v]] = g._names[v]
                songs.append({
                    "id": sid,
                    "step": i,
                    "track_id": track_id,
                    "track_name": track_name,
                    "from_id": g._ids[u],
                    "to_id": g._ids[v],
                    "artists": [g._names[u], g._names[v]],
                })
                ids.append(sid)
            song_ids.append(ids)
        links = []
        for i in range(len(kept) - 1):
            for a, (_, va, _) in zip(song_ids[i], kept[i]):
                for b, (ub, _, _) in zip(song_ids[i + 1], kept[i + 1]):
                    if va == ub:
                        links.append({"from": a, "to": b, "via": g._names[va]})
        return {
            "steps": len(levels),
            "route_count": route_count,
            "source": {"id": g._ids[s], "name": g._names[s]},
            "target": {"id": g._ids[root], "name": g._names[root]},
            "artists": artists,
            "songs": songs,
            "links": links,
            "truncated": truncated,
        }

    def histogram(self) -> Dict[int, int]:
        """How many artists sit at each distance (unreachable ones excluded)."""
        out: Dict[int, int] = {}
        for d in self.dist:
            if d >= 0:
                out[d] = out.get(d, 0) + 1
        return dict(sorted(out.items()))


def merge_neighbor_maps(maps: Iterable[NeighborMap]) -> Dict[str, Dict[str, Mapping[str, Any]]]:
    """Union several neighbor maps (e.g. the same artist cached under different settings)."""
    merged: Dict[str, Dict[str, Mapping[str, Any]]] = {}
    for m in maps:
        for aid, neighbors in m.items():
            merged.setdefault(aid, {}).update(neighbors)
    return merged


def load_cached_graph(store: Any) -> ArtistGraph:
    """Build the graph from every cached neighbor map plus the MusicBrainz data."""
    from . import checked, musicbrainz

    by_artist: Dict[str, Dict[str, Mapping[str, Any]]] = {}
    for artist_id, neighbors in store.iter_neighbor_maps():
        by_artist.setdefault(artist_id, {}).update(neighbors)
    return ArtistGraph.from_neighbor_maps(musicbrainz.add_to(by_artist, checked.current()))
