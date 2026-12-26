"""The first design, kept in benchmarks/ so its numbers can be reproduced."""
import sys
from pathlib import Path
import random
from collections import deque

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "benchmarks"))
from first_design import ArtistGraph, shortest_path


def _random_graph(rng, n, p):
    nodes = [f"a{i}" for i in range(n)]
    g = {v: {} for v in nodes}
    for i in range(n):
        for j in range(i + 1, n):
            if rng.random() < p:
                t = {"track_id": f"t{i}_{j}", "track_name": f"song {i}-{j}"}
                g[nodes[i]][nodes[j]] = t
                g[nodes[j]][nodes[i]] = t
    return g


def _bfs_distance(g, s, t):
    seen = {s: 0}
    q = deque([s])
    while q:
        u = q.popleft()
        if u == t:
            return seen[u]
        for v in g[u]:
            if v not in seen:
                seen[v] = seen[u] + 1
                q.append(v)
    return None


def _is_valid_path(g, path, s, t):
    names = [path[0]["artist_name"]] + [step["next_artist_name"] for step in path]
    if names[0] != s or names[-1] != t:
        return False
    return all(b in g[a] for a, b in zip(names, names[1:]))


@pytest.mark.parametrize("seed", range(150))
def test_matches_plain_bfs(seed):
    rng = random.Random(seed)
    g = _random_graph(rng, rng.randint(6, 40), rng.choice([0.05, 0.08, 0.12, 0.2]))
    s, t = rng.sample(sorted(g), 2)
    expected = _bfs_distance(g, s, t)

    path, _ = shortest_path(
        s, t, max_depth=50, max_nodes=10_000, get_neighbors=lambda a: g.get(a, {})
    )

    if expected is None:
        assert path is None
    else:
        assert path is not None and len(path) == expected
        assert _is_valid_path(g, path, s, t)


def test_max_depth_is_total_path_length():
    # A-B-C-D: length 3. The old per-side cap let max_depth=2 return paths of up to 2+2.
    g = {
        "A": {"B": {}},
        "B": {"A": {}, "C": {}},
        "C": {"B": {}, "D": {}},
        "D": {"C": {}},
    }
    assert shortest_path("A", "D", max_depth=2, max_nodes=100, get_neighbors=g.get)[0] is None
    assert len(shortest_path("A", "D", max_depth=3, max_nodes=100, get_neighbors=g.get)[0]) == 3


def _edge(name, track):
    return {"track_name": track, "neighbor_name": name}


def _random_maps(rng, n, p):
    maps = {f"a{i}": {} for i in range(n)}
    for i in range(n):
        for j in range(i + 1, n):
            if rng.random() < p:
                # Store only one direction sometimes: the cache can be lopsided.
                maps[f"a{i}"][f"a{j}"] = _edge(f"A{j}", f"s{i}-{j}")
                if rng.random() < 0.5:
                    maps[f"a{j}"][f"a{i}"] = _edge(f"A{i}", f"s{i}-{j}")
    return maps


def _plain_bfs(maps, source):
    adj = {}
    for a, ns in maps.items():
        for b in ns:
            adj.setdefault(a, set()).add(b)
            adj.setdefault(b, set()).add(a)
    dist = {source: 0}
    q = deque([source])
    while q:
        u = q.popleft()
        for v in adj.get(u, ()):
            if v not in dist:
                dist[v] = dist[u] + 1
                q.append(v)
    return dist


def test_csr_is_symmetric_and_deduplicated():
    g = ArtistGraph.from_neighbor_maps(
        {
            "drake": {"future": _edge("Future", "Jumpman")},
            "future": {"drake": _edge("Drake", "Jumpman"), "wizkid": _edge("Wizkid", "x")},
        }
    )
    assert len(g) == 3
    assert g.edge_count == 2  # drake-future counted once despite both directions cached
    d, f, w = (g.index_of(a) for a in ("drake", "future", "wizkid"))
    assert sorted(g.neighbors(f)) == sorted([d, w])
    assert list(g.neighbors(w)) == [f]  # reverse edge added though wizkid was never cached


@pytest.mark.parametrize("seed", range(30))
def test_distances_match_plain_bfs(seed):
    rng = random.Random(seed)
    maps = _random_maps(rng, rng.randint(2, 60), rng.choice([0.03, 0.08, 0.15]))
    source = rng.choice(sorted(maps))
    table = ArtistGraph.from_neighbor_maps(maps).bfs_from(source)
    expected = _plain_bfs(maps, source)
    for artist in maps:
        assert table.distance(artist) == expected.get(artist)


def test_path_walks_parent_pointers_to_target():
    maps = {
        "drake": {"future": _edge("Future", "Jumpman")},
        "future": {"metro": _edge("Metro Boomin", "Mask Off")},
        "metro": {"21": _edge("21 Savage", "Ghostface Killers")},
    }
    table = ArtistGraph.from_neighbor_maps(maps).bfs_from("drake")
    assert table.distance("21") == 3
    path = table.path("21")
    assert [s["via_track_name"] for s in path] == ["Ghostface Killers", "Mask Off", "Jumpman"]
    assert path[-1]["next_artist_name"] == "drake"
    assert table.path("drake") == []
    assert table.distance("nobody") is None and table.path("nobody") is None
    assert table.histogram() == {0: 1, 1: 1, 2: 1, 3: 1}


def test_unknown_source_gives_empty_table():
    g = ArtistGraph.from_neighbor_maps({"a": {"b": _edge("B", "t")}})
    t = g.bfs_from("zzz")
    assert t.distance("a") is None
