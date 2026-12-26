"""The game's rules, with a fake clock."""
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from drake_number import api, checked, musicbrainz as mb, puzzles
from drake_number.game import BASE_POINTS, EXTRA_HOP_PENALTY, PAST_DAYS, Game, GameError, rarity_points
from drake_number.puzzles import Artist
from drake_number.world import World
from test_checked import FakeMusicBrainz, turn_on  # noqa: F401  (fixture)

NAMES = {"taylor": "Taylor Swift", "kendrick": "Kendrick Lamar", "drake": "Drake",
         "weeknd": "The Weeknd", "rihanna": "Rihanna"}
# Taylor - Kendrick - Drake - Weeknd - Rihanna, plus a shortcut Drake - Rihanna.
SONGS = [("taylor", "kendrick", "Bad Blood (Remix)"), ("kendrick", "drake", "Poetic Justice"),
         ("drake", "weeknd", "Crew Love"), ("weeknd", "rihanna", "Love Me"), ("drake", "rihanna", "Work")]
POP = {"mb:Bad Blood (Remix)": 72, "mb:Poetic Justice": 61, "mb:Crew Love": 68, "mb:Love Me": 20, "mb:Work": 90}


def world(songs=SONGS, names=NAMES):
    data = mb.Collaborations()
    for a, b, title in songs:
        for m in (a, b):
            data.artists[m] = {"name": names.get(m, m), "spotify": [], "read": None}
        data.pairs[mb._pair(a, b)] = {"song": title, "recording": title, "artists": 2, "date": ""}
    return World.from_collaborations(data)


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def make_game(clock=None, w=None, **kw):
    return Game(w or world(), song_popularity=POP.get, clock=clock or Clock(), **kw)


def new_run(game, a="mb:taylor", b="mb:rihanna"):
    return game.start(game.between(a, b, "2027-01-08"))


def test_daily_puzzle_is_deterministic_and_has_true_par():
    game = make_game()
    a, b = game.daily("2027-01-08"), game.daily("2027-01-08")
    assert a == b
    assert a.par == game.world.distance(game.world.index(a.source_id), game.world.index(a.target_id))
    assert a.source_id != a.target_id


def test_puzzle_par_uses_shortcut():
    p = make_game().between("mb:taylor", "mb:rihanna", "2027-01-08")
    assert p.par == 3  # taylor-kendrick-drake-rihanna, not via weeknd (4)


def test_full_run_scores_par_time_and_rarity():
    clock = Clock()
    game = make_game(clock)
    run = new_run(game)
    assert game.guess(run.run_id, "kendrick lamar")[0].track_name == "Bad Blood (Remix)"
    clock.t += 30  # 60 of 90 seconds left
    game.guess(run.run_id, "DRAKE")
    # Drake has a song with Rihanna, so the last step fills in by itself.
    r = game.get_run(run.run_id)
    assert r.finished and r.hops[-1].artist_id == "mb:rihanna" and r.hops[-1].track_name == "Work"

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
    run = new_run(game)
    # Wander back to Taylor once before heading to Drake (auto-fills Rihanna).
    for name in ["Kendrick Lamar", "Taylor Swift", "Kendrick Lamar", "Drake"]:
        game.guess(run.run_id, name)
    result = game.finish(run.run_id)
    assert result["hops"] == 5
    assert result["points"]["extra_hops"] == -2 * EXTRA_HOP_PENALTY


def test_wrong_guess_is_rejected_and_chain_unchanged():
    game = make_game()
    run = new_run(game)
    with pytest.raises(GameError, match="No song found"):
        game.guess(run.run_id, "Drake")  # Taylor and Drake don't share a song here
    assert game.get_run(run.run_id).hops == []


def test_guess_by_artist_id_from_autocomplete():
    game = make_game()
    run = new_run(game)
    assert game.guess(run.run_id, "mb:kendrick")[0].artist_name == "Kendrick Lamar"


def test_time_limit_is_enforced_on_the_server():
    clock = Clock()
    game = make_game(clock)
    run = new_run(game)
    clock.t += 91
    with pytest.raises(GameError, match="Time"):
        game.guess(run.run_id, "Kendrick Lamar")
    assert game.finish(run.run_id)["score"] == 0


def test_undo_and_suggest():
    game = make_game()
    run = new_run(game)
    game.guess(run.run_id, "Kendrick Lamar")
    game.undo(run.run_id)
    assert game.get_run(run.run_id).current_id == "mb:taylor"
    assert [s["name"] for s in game.suggest("ke")] == ["Kendrick Lamar"]
    assert [s["name"] for s in game.suggest("the w")] == ["The Weeknd"]
    assert game.suggest("") == []


def test_runs_are_bounded_lru(monkeypatch):
    import drake_number.game as gm

    monkeypatch.setattr(gm, "MAX_RUNS", 3)
    game = make_game()
    runs = [new_run(game) for _ in range(4)]
    with pytest.raises(GameError, match="expired"):
        game.get_run(runs[0].run_id)
    assert game.get_run(runs[3].run_id)


def test_rarity_points():
    assert rarity_points(100) == 0
    assert rarity_points(0) == 100
    assert rarity_points(None) == 50


def test_the_whole_game_through_the_api(monkeypatch):
    monkeypatch.setattr(api, "_is_mock", lambda: True)
    client = TestClient(api.app)
    ask = lambda path, **body: client.post("/api/game/" + path, json=body)

    listed = client.get("/api/game/puzzles").json()
    assert len(listed["past"]) == PAST_DAYS and listed["today"] not in [p["date"] for p in listed["past"]]
    yesterday = listed["past"][0]
    assert (yesterday["source"], yesterday["target"], yesterday["par"]) == ("Kendrick Lamar", "The Weeknd", 2)
    start = ask("start", date=yesterday["date"]).json()
    assert start["puzzle"]["par"] == 2
    run_id = start["run_id"]
    assert ask("guess", run_id=run_id, guess="Rihanna").status_code == 400
    # Drake has a song with The Weeknd, so one name finishes a 2-step puzzle.
    one = ask("guess", run_id=run_id, guess="drake").json()
    assert one["reached"] is True
    assert [h["artist_name"] for h in one["hops"]] == ["Drake", "The Weeknd"]
    result = ask("finish", run_id=run_id).json()
    assert result["reached"] and result["hops"] == 2 and result["score"] > 1000
    assert client.get("/api/game/suggest", params={"q": "tay"}).json()[0]["name"] == "Taylor Swift"
    assert ask("start").json()["puzzle"]["puzzle_id"] == listed["today"]
    for closed in ("2020-01-01", "2999-01-01", "nonsense"):
        assert ask("start", date=closed).status_code == 400


def test_two_step_puzzle_needs_only_one_name():
    game = make_game()
    run = new_run(game, "mb:kendrick", "mb:weeknd")  # Kendrick - Drake - Weeknd
    assert run.puzzle.par == 2
    game.guess(run.run_id, "Drake")
    r = game.get_run(run.run_id)
    assert r.finished and [h.artist_name for h in r.hops] == ["Drake", "The Weeknd"]
    assert r.hops[-1].track_name == "Crew Love"
    result = game.finish(run.run_id)
    assert result["reached"] and result["hops"] == 2 and result["points"]["extra_hops"] == 0


def listed(**days):
    """A list of puzzles: {date: pair}. Dates are written d2027_01_08."""
    return {day[1:].replace("_", "-"): tuple(Artist(n.title(), f"mb:{n}", "") for n in pair) for day, pair in days.items()}


def test_the_list_decides_a_days_puzzle_and_how_names_are_written():
    p = make_game(puzzles=listed(d2027_01_08=("weeknd", "taylor"))).daily("2027-01-08")
    assert (p.source_id, p.target_id, p.par, p.puzzle_id) == ("mb:weeknd", "mb:taylor", 3, "2027-01-08")
    assert (p.source_name, p.target_name) == ("Weeknd", "Taylor")


@pytest.mark.parametrize("pair", [("drake", "kendrick"), ("drake", "loner"), ("drake", "gone")])
def test_a_listed_pair_that_cannot_be_played_is_replaced(pair):
    """They have a song together, nothing connects them, or one isn't in the data."""
    game = make_game(w=world(SONGS + [("loner", "friend", "Tour")]), puzzles=listed(d2027_01_08=pair))
    assert game.daily("2027-01-08").par >= 2


def test_past_puzzles_stay_open_for_a_month():
    game = make_game()
    days = [p.puzzle_id for p in game.open_on("2027-01-08")]
    assert days[0] == "2027-01-08" and days[-1] == "2026-12-09" and len(days) == PAST_DAYS + 1
    assert game.play("2026-12-09", "2027-01-08") == game.daily("2026-12-09")
    for closed in ("2026-12-08", "2027-01-09", "", "tuesday"):
        with pytest.raises(GameError, match="isn't open"):
            game.play(closed, "2027-01-08")


def test_the_written_list_is_sound():
    """Every day there, once, with artists we know, from two scenes, and nobody back too soon."""
    written = puzzles.written()
    days = [date.fromisoformat(d) for d in written]
    assert days == [days[0] + timedelta(i) for i in range(len(days))]
    assert len({frozenset(p) for p in written.values()}) == len(written)
    seen = {}
    for day, pair in zip(days, written.values()):
        assert pair[0].scene != pair[1].scene
        for a in pair:
            assert (day - seen.get(a.name, date.min)).days > puzzles.REST_DAYS, f"{a.name} is back too soon on {day}"
            seen[a.name] = day


def test_new_puzzles_follow_the_rules(monkeypatch):
    who = {n: Artist(n, f"mb:{n}", scene) for n, scene in
           [("a", "rap"), ("b", "pop"), ("c", "rock"), ("d", "rap"), ("e", "latin"), ("f", "indie")]}
    monkeypatch.setattr(puzzles, "artists", lambda: who)
    monkeypatch.setattr(puzzles, "written", lambda: {"2027-01-01": (who["a"], who["b"])})
    monkeypatch.setattr(puzzles, "WELL_KNOWN", 0)
    w = world([(n, hub, f"{n} {hub}") for n in who for hub in ("x", "y")], {})  # everyone two apart, two ways
    (first, second) = puzzles.more(w, date(2027, 1, 3))
    assert [first[0], second[0]] == ["2027-01-02", "2027-01-03"]
    assert not {"a", "b"} & {*first[1:], *second[1:]} and not {*first[1:]} & {*second[1:]}
    for _, x, y in (first, second):
        assert who[x].scene != who[y].scene


def test_a_game_carries_on_when_newer_data_arrives():
    game = make_game()
    run, today = new_run(game), game.daily("2027-01-08")
    newer = make_game(w=world(SONGS + [("taylor", "drake", "Brand New")]), previous=game)
    assert newer.daily("2027-01-08") == today
    assert newer.guess(run.run_id, "drake")[0].track_name == "Brand New"
    result = newer.finish(run.run_id)
    assert result["hops"] == 2 and result["points"]["extra_hops"] == 0


# ----- the full data -----
def test_the_game_knows_every_song_path_finder_does(turn_on, monkeypatch):
    """A real song used to be refused if the small data file lacked it."""
    turn_on(FakeMusicBrainz([]))
    songs = [("a", "b", "One"), ("b", "c", "Two"), ("c", "d", "Three")]
    monkeypatch.setattr(checked, "_world", ((api.checked.db.path(), mb.shipped()), world(songs, {})))
    client = TestClient(api.app)
    monkeypatch.setattr(api, "_current_game", None)
    monkeypatch.setattr(puzzles, "written", lambda: {api._new_york_date(): (Artist("a", "mb:a", ""), Artist("d", "mb:d", ""))})
    run = client.post("/api/game/start", json={}).json()
    assert run["puzzle"]["par"] == 3
    reply = client.post("/api/game/guess", json={"run_id": run["run_id"], "guess": "b"})
    assert reply.status_code == 200 and reply.json()["hops"][0]["track_name"] == "One"


# ----- names people type -----
def names_world():
    names = {"drake": "Drake", "ye": "Ye", "rocky": "A$AP Rocky", "jp": "宇多田ヒカル",
             "drakeo": "Drakeo the Ruler", "jay": "JAŸ-Z"}
    pairs = [("drake", "ye"), ("drake", "rocky"), ("drake", "jp"), ("drake", "drakeo"), ("ye", "rocky"), ("ye", "jay")]
    return world([(a, b, f"{a} {b}") for a, b in pairs], names)


@pytest.mark.parametrize("typed, found", [
    ("kanye", "Ye"), ("Kanye West", "Ye"), ("asap rocky", "A$AP Rocky"), ("a$ap", "A$AP Rocky"), ("jay-z", "JAŸ-Z"),
])
def test_other_spellings_are_understood(typed, found):
    assert make_game(w=names_world()).suggest(typed)[0]["name"] == found


def test_guess_accepts_an_old_name_or_a_typo_but_not_symbols():
    game = make_game(w=names_world())
    run = new_run(game, "mb:drake", "mb:jay")
    for wrong in ("!!!", "Jay-Z"):  # symbols, and someone with no song with Drake here
        with pytest.raises(GameError):
            game.guess(run.run_id, wrong)
    assert game.guess(run.run_id, "Drakeo the Rular")[0].artist_name == "Drakeo the Ruler"
    game.undo(run.run_id)
    assert game.guess(run.run_id, "Kanye West")[0].artist_name == "Ye"


def test_suggestions_put_the_best_connected_artist_first():
    assert [s["name"] for s in make_game(w=names_world()).suggest("dra")] == ["Drake", "Drakeo the Ruler"]


def test_daily_puzzles_do_not_keep_repeating():
    # Twelve artists who all know one person, plus one a step further away.
    songs = [("hub", f"a{i}", f"s{i}") for i in range(12)] + [("a0", "far", "x")]
    game = make_game(w=world(songs, {}))
    pairs = [game.daily(str(date(2027, 1, 1) + timedelta(i))) for i in range(30)]
    assert len({(p.source_id, p.target_id) for p in pairs}) > 20


def test_puzzles_start_and_end_on_the_chosen_artists():
    game = make_game(pool=["mb:taylor", "mb:rihanna", "mb:gone"])
    assert {game.daily(f"2027-01-{d:02}").source_id for d in range(1, 21)} == {"mb:taylor", "mb:rihanna"}
