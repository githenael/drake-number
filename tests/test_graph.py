"""Tests for the CSR collaboration graph and precomputed distance tables."""
import random
from collections import deque

import pytest

from drake_number.graph import ArtistGraph, load_cached_graph
from drake_number.storage_memory import MemoryNeighborStore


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


def test_loads_from_neighbor_store_across_settings():
    store = MemoryNeighborStore()
    store.set_artist_neighbors("drake", "album", 100, "US", {"future": _edge("Future", "t1")})
    store.set_artist_neighbors("drake", "album,single", 400, "US", {"rihanna": _edge("Rihanna", "t2")})
    g = load_cached_graph(store)
    assert g.edge_count == 2
    assert g.bfs_from("drake").distance("rihanna") == 1


def test_unknown_source_gives_empty_table():
    g = ArtistGraph.from_neighbor_maps({"a": {"b": _edge("B", "t")}})
    t = g.bfs_from("zzz")
    assert t.distance("a") is None


def test_drake_number_endpoint(monkeypatch):
    import os

    os.environ.setdefault("PROVIDER", "mock")
    os.environ.setdefault("SPOTIFY_CLIENT_ID", "x")
    os.environ.setdefault("SPOTIFY_CLIENT_SECRET", "x")
    from fastapi.testclient import TestClient

    from drake_number import api

    store = MemoryNeighborStore()
    store.set_artist_neighbors("d", "album", 100, "US", {"f": _edge("Future", "Jumpman")})
    store.set_artist_neighbors("f", "album", 100, "US", {"m": _edge("Metro", "Mask Off")})
    monkeypatch.setattr(api, "get_neighbor_store", lambda: store)
    api._distance_tables.clear()

    body = TestClient(api.app).get("/api/drake-number/m", params={"target": "d"}).json()
    assert body["drake_number"] == 2
    assert [s["via_track_name"] for s in body["path"]] == ["Mask Off", "Jumpman"]
    assert body["graph"] == {"artists": 3, "collaborations": 2}

    missing = TestClient(api.app).get("/api/drake-number/zzz", params={"target": "d"}).json()
    assert missing["drake_number"] is None
