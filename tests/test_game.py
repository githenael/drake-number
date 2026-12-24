"""Tests for the Six Degrees game logic (pure, with a fake clock)."""
import pytest

from drake_number.game import (
    BASE_POINTS,
    EXTRA_HOP_PENALTY,
    Game,
    GameError,
    normalize,
    rarity_points,
)
from drake_number.graph import ArtistGraph


def edge(name, track, tid):
    return {"neighbor_name": name, "track_name": track, "track_id": tid}


# Taylor - Kendrick - Drake - Weeknd - Rihanna, plus a shortcut Drake - Rihanna.
MAPS = {
    "taylor": {"kendrick": edge("Kendrick Lamar", "Bad Blood (Remix)", "t1")},
    "kendrick": {
        "taylor": edge("Taylor Swift", "Bad Blood (Remix)", "t1"),
        "drake": edge("Drake", "Poetic Justice", "t2"),
    },
    "drake": {
        "kendrick": edge("Kendrick Lamar", "Poetic Justice", "t2"),
        "weeknd": edge("The Weeknd", "Crew Love", "t3"),
        "rihanna": edge("Rihanna", "Work", "t5"),
    },
    "weeknd": {
        "drake": edge("Drake", "Crew Love", "t3"),
        "rihanna": edge("Rihanna", "Can't Remember to Forget You", "t4"),
    },
    "rihanna": {"weeknd": edge("The Weeknd", "x", "t4"), "drake": edge("Drake", "Work", "t5")},
}
NAMES = {"taylor": "Taylor Swift", "kendrick": "Kendrick Lamar", "drake": "Drake",
         "weeknd": "The Weeknd", "rihanna": "Rihanna"}
POP = {"t1": 72, "t2": 61, "t3": 68, "t4": 20, "t5": 90}


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def make_game(clock=None, **kw):
    maps = {a: dict(ns) for a, ns in MAPS.items()}
    # give every artist its display name
    for a, ns in maps.items():
        for b in ns:
            ns[b] = {**ns[b], "neighbor_name": NAMES[b]}
    g = ArtistGraph.from_neighbor_maps(maps)
    return Game(g, track_popularity=POP.get, clock=clock or Clock(), min_degree=1, **kw)


def test_normalize_ignores_case_accents_punctuation_and_the():
    assert normalize("The Weeknd") == normalize("weeknd") == "weeknd"
    assert normalize("Beyoncé") == "beyonce"
    assert normalize("Tyler, The Creator") == normalize("tyler the creator")


def test_daily_puzzle_is_deterministic_and_has_true_par():
    game = make_game()
    a, b = game.daily("2027-01-08"), game.daily("2027-01-08")
    assert a == b
    assert a.par == game.graph.bfs_from(a.source_id).distance(a.target_id)
    assert a.source_id != a.target_id


def test_custom_puzzle_par_uses_shortcut():
    p = make_game().custom("taylor", "rihanna")
    assert p.par == 3  # taylor-kendrick-drake-rihanna, not via weeknd (4)


def test_full_run_scores_par_time_and_rarity():
    clock = Clock()
    game = make_game(clock)
    run = game.start(game.custom("taylor", "rihanna"))
    assert game.guess(run.run_id, "kendrick lamar").track_name == "Bad Blood (Remix)"
    clock.t += 30  # 60 of 90 seconds left
    game.guess(run.run_id, "DRAKE")
    # Drake has a song with Rihanna, so the last step fills in by itself.
    r = game.get_run(run.run_id)
    assert r.finished and r.hops[-1].artist_id == "rihanna" and r.hops[-1].track_name == "Work"

    result = game.finish(run.run_id)
    assert result["reached"] and result["hops"] == 3 and result["par"] == 3
    assert result["points"]["base"] == BASE_POINTS
    assert result["points"]["extra_hops"] == 0
    assert result["points"]["time_bonus"] == 200  # 300 * 60/90
    assert result["points"]["rarity"] == rarity_points(72) + rarity_points(61) + rarity_points(90)
    assert result["score"] == sum(result["points"].values())
    assert [s["next_artist_name"] for s in result["optimal"]][-1] == "Rihanna"
    assert "3 steps (best 3)" in result["share"]


def test_longer_route_is_penalized_but_rare_songs_still_count():
    game = make_game()
    run = game.start(game.custom("taylor", "rihanna"))
    # Wander back to Taylor once before heading to Drake (auto-fills Rihanna).
    for name in ["Kendrick Lamar", "Taylor Swift", "Kendrick Lamar", "Drake"]:
        game.guess(run.run_id, name)
    result = game.finish(run.run_id)
    assert result["hops"] == 5
    assert result["points"]["extra_hops"] == -2 * EXTRA_HOP_PENALTY


def test_wrong_guess_is_rejected_and_chain_unchanged():
    game = make_game()
    run = game.start(game.custom("taylor", "rihanna"))
    with pytest.raises(GameError, match="No song found"):
        game.guess(run.run_id, "Drake")  # Taylor and Drake don't share a song here
    assert game.get_run(run.run_id).hops == []


def test_guess_by_artist_id_from_autocomplete():
    game = make_game()
    run = game.start(game.custom("taylor", "rihanna"))
    assert game.guess(run.run_id, "kendrick").artist_name == "Kendrick Lamar"


def test_time_limit_is_enforced_on_the_server():
    clock = Clock()
    game = make_game(clock)
    run = game.start(game.custom("taylor", "rihanna"))
    clock.t += 91
    with pytest.raises(GameError, match="Time"):
        game.guess(run.run_id, "Kendrick Lamar")
    assert game.finish(run.run_id)["score"] == 0


def test_undo_and_suggest():
    game = make_game()
    run = game.start(game.custom("taylor", "rihanna"))
    game.guess(run.run_id, "Kendrick Lamar")
    game.undo(run.run_id)
    assert game.get_run(run.run_id).current_id == "taylor"
    assert [s["name"] for s in game.suggest("ke")] == ["Kendrick Lamar"]
    assert [s["name"] for s in game.suggest("the w")] == ["The Weeknd"]
    assert game.suggest("") == []


def test_runs_are_bounded_lru(monkeypatch):
    import drake_number.game as gm

    monkeypatch.setattr(gm, "MAX_RUNS", 3)
    game = make_game()
    runs = [game.start(game.custom("taylor", "rihanna")) for _ in range(4)]
    with pytest.raises(GameError, match="expired"):
        game.get_run(runs[0].run_id)
    assert game.get_run(runs[3].run_id)


def test_rarity_points():
    assert rarity_points(100) == 0
    assert rarity_points(0) == 100
    assert rarity_points(None) == 50


def test_game_endpoints_with_mock_provider(monkeypatch):
    import os

    os.environ.setdefault("PROVIDER", "mock")
    os.environ.setdefault("SPOTIFY_CLIENT_ID", "x")
    os.environ.setdefault("SPOTIFY_CLIENT_SECRET", "x")
    from fastapi.testclient import TestClient

    from drake_number import api
    from drake_number.storage_memory import MemoryNeighborStore

    monkeypatch.setattr(api, "get_neighbor_store", lambda: MemoryNeighborStore())
    monkeypatch.setattr(api, "get_config", lambda: type("C", (), {"provider": "mock"})())
    api._game_state.update(game=None, built_at=0.0)
    client = TestClient(api.app)

    start = client.post(
        "/api/game/start",
        json={"mode": "custom", "source_id": "artist-taylor", "target_id": "artist-drake"},
    ).json()
    assert start["puzzle"]["par"] == 2
    run_id = start["run_id"]

    bad = client.post("/api/game/guess", json={"run_id": run_id, "guess": "Rihanna"})
    assert bad.status_code == 400
    # Kendrick has a song with Drake, so one name finishes a 2-step puzzle.
    one = client.post("/api/game/guess", json={"run_id": run_id, "guess": "kendrick lamar"}).json()
    assert one["reached"] is True
    assert [h["artist_name"] for h in one["hops"]] == ["Kendrick Lamar", "Drake"]

    same = client.post(
        "/api/game/start",
        json={"mode": "custom", "source_name": "drake", "target_name": "kendrick"},
    )
    assert same.status_code == 400 and "already have a song together" in same.json()["detail"]

    result = client.post("/api/game/finish", json={"run_id": run_id}).json()
    assert result["reached"] and result["hops"] == 2 and result["score"] > 1000
    assert client.get("/api/game/suggest", params={"q": "tay"}).json()[0]["name"] == "Taylor Swift"
    daily = client.post("/api/game/start", json={"mode": "daily"})
    assert daily.status_code == 200


def test_resolve_artist_accepts_typed_names():
    g = make_game()
    assert g.resolve_artist("drake") == "drake"            # exact id
    assert g.resolve_artist("KENDRICK LAMAR") == "kendrick"  # exact name, any case
    assert g.resolve_artist("the weeknd") == "weeknd"
    assert g.resolve_artist("tay") == "taylor"              # typed prefix, nothing picked
    with pytest.raises(GameError):
        g.resolve_artist("kanye")                          # not in the graph yet
    with pytest.raises(GameError):
        g.resolve_artist("   ")


def test_two_step_puzzle_needs_only_one_name():
    game = make_game()
    run = game.start(game.custom("kendrick", "weeknd"))  # Kendrick - Drake - Weeknd
    assert run.puzzle.par == 2
    game.guess(run.run_id, "Drake")
    r = game.get_run(run.run_id)
    assert r.finished and [h.artist_id for h in r.hops] == ["drake", "weeknd"]
    assert r.hops[-1].track_name == "Crew Love"
    result = game.finish(run.run_id)
    assert result["reached"] and result["hops"] == 2 and result["points"]["extra_hops"] == 0


def test_custom_pair_that_already_shares_a_song_is_rejected():
    game = make_game()
    with pytest.raises(GameError, match="already have a song together") as exc:
        game.custom("drake", "kendrick")
    assert "Poetic Justice" in str(exc.value)
