"""The bidirectional search must return a true shortest path.

Checked against a plain single-source BFS on many random collaboration graphs.
"""
import random
from collections import deque
from unittest.mock import patch

import pytest

from drake_number.bfs import shortest_path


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

    with patch("drake_number.bfs.get_artist", side_effect=lambda a: {"name": a}), patch(
        "drake_number.path_refinement.refine_path", side_effect=lambda p, *a, **k: p
    ):
        path, _ = shortest_path(
            s, t, max_depth=50, max_nodes=10_000, get_neighbors_fn=lambda a: g.get(a, {})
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
    with patch("drake_number.bfs.get_artist", side_effect=lambda a: {"name": a}), patch(
        "drake_number.path_refinement.refine_path", side_effect=lambda p, *a, **k: p
    ):
        assert shortest_path("A", "D", max_depth=2, get_neighbors_fn=g.get)[0] is None
        assert len(shortest_path("A", "D", max_depth=3, get_neighbors_fn=g.get)[0]) == 3
