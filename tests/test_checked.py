"""Reading picked artists from MusicBrainz, and saying how sure an answer is. No network."""
import json

import pytest
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from drake_number import answer_key, api, checked, musicbrainz as mb
from drake_number.cli import _compute_widening
from drake_number.graph import load_cached_graph
from drake_number.storage_memory import MemoryNeighborStore

JOR, REMI, FIKE = "j" * 22, "r" * 22, "f" * 22
NAMES = {"m-jor": "Jorjiana", "m-remi": "Remi Wolf", "m-fike": "Dominic Fike"}
LINKS = {"m-jor": JOR, "m-remi": REMI, "m-fike": FIKE}


def song(title, *artists, isrc=True, kind="Album", status="Official", extra=()):
    return {"id": "r-" + title, "title": title, "isrcs": ["X"] if isrc else [], "first-release-date": "2026",
            "releases": [{"status": status, "release-group": {"primary-type": kind, "secondary-types": list(extra)}}],
            "artist-credit": [{"joinphrase": " & ", "artist": {"id": a, "name": NAMES.get(a, a)}} for a in artists]}


SONGS = [song("CITY OF STEEL", "m-fike", "m-jor", isrc=False), song("Photo ID", "m-remi", "m-fike")]


class FakeMusicBrainz:
    def __init__(self, songs=SONGS, listed=None, down=False):
        self.songs, self.listed, self.down, self.calls = songs, listed, down, []

    def fetch(self, path, **params):
        self.calls.append(path)
        if self.down:
            raise RuntimeError("HTTP 503")
        if path == "url":
            who = [m for m, s in LINKS.items() if params["resource"].endswith(s)]
            return {"relations": [{"artist": {"id": who[0]}}]} if who else None
        if path == "artist":
            wanted = mb.plain(params["query"].split('"')[1])
            return {"artists": [{"id": m, "name": n} for m, n in NAMES.items() if mb.plain(n) == wanted]}
        if path == "recording":
            who = params["query"].split()[0].removeprefix("arid:")
            mine = [s for s in self.songs if who in [c["artist"]["id"] for c in s["artist-credit"]]]
            return {"recordings": mine if params["offset"] == 0 else [],
                    "count": len(mine) if self.listed is None else self.listed}
        mbid = path.split("/")[1]
        return {"id": mbid, "name": NAMES[mbid],
                "relations": [{"url": {"resource": "https://open.spotify.com/artist/" + LINKS[mbid]}}]}


@pytest.fixture
def turn_on(monkeypatch):
    """Switch the reader on with a fake MusicBrainz and an empty song cache."""
    def on(fake=None, store=None):
        reader = checked.Reader(fake or FakeMusicBrainz())
        monkeypatch.setattr(checked, "_reader", reader)
        monkeypatch.setattr(api, "get_neighbor_store", lambda: store or MemoryNeighborStore())
        api._distance_tables.clear()
        return reader
    yield on
    api._distance_tables.clear()


def compute(monkeypatch, answer):
    async def live(request, body):
        return answer

    monkeypatch.setattr(api, "_live_search", live)
    monkeypatch.setattr(api.limiter, "enabled", False)
    return TestClient(api.app).post("/api/compute", json={"source": {"id": JOR}, "target": {"id": REMI}})


def found(steps):
    return {"source": {"id": JOR, "name": "Jorjiana"}, "target": {"id": REMI, "name": "Remi Wolf"},
            "steps": steps, "path": [{}] * steps, "stats": {}}


def failure(code, **more):
    return JSONResponse(status_code=404, content={"code": code, "source": None, "target": None, **more})


@pytest.mark.parametrize("answer", [
    found(5),
    failure("NO_PATH"),
    failure("RATE_LIMITED", error_type="rate_limited"),
    failure("SERVER_ERROR"),
], ids=["a longer route", "no route", "Spotify says slow down", "Spotify is down"])
def test_musicbrainz_corrects_the_search(turn_on, monkeypatch, answer):
    turn_on()
    reply = compute(monkeypatch, answer)
    body = reply.json()
    assert reply.status_code == 200 and body["steps"] == 2
    assert [s["track_name"] for s in body["path"]] == ["CITY OF STEEL", "Photo ID"]
    assert body["source"]["name"] == "Jorjiana" and body["target"]["name"] == "Remi Wolf"
    assert body["coverage"]["checked"] is True


def test_no_route_is_never_called_settled(turn_on, monkeypatch):
    turn_on(FakeMusicBrainz(songs=[song("Solo A", "m-jor"), song("Solo B", "m-remi")]))
    reply = compute(monkeypatch, failure("NO_PATH"))
    assert reply.status_code == 404
    assert reply.json()["coverage"]["checked"] is False
    assert [a["state"] for a in reply.json()["coverage"]["artists"]] == ["read", "read"]


@pytest.mark.parametrize("fake", [FakeMusicBrainz(down=True), None], ids=["down", "off"])
def test_the_search_still_answers_without_musicbrainz(turn_on, monkeypatch, fake):
    if fake:
        turn_on(fake)
    body = compute(monkeypatch, found(5)).json()
    assert body["steps"] == 5
    assert "coverage" not in body if fake is None else body["coverage"]["checked"] is False


@pytest.mark.parametrize("steps, complete, settled", [
    (1, 0, True), (2, 0, False), (2, 1, True), (3, 1, False), (3, 2, True), (4, 2, False), (0, 2, False),
])
def test_what_counts_as_settled(turn_on, monkeypatch, steps, complete, settled):
    reader = turn_on()
    states = iter(["read"] * complete + ["partly"] * (2 - complete))
    monkeypatch.setattr(reader, "state", lambda _: {"state": next(states)})
    assert reader.coverage({"id": "a"}, {"id": "b"}, steps)["checked"] is settled


def test_a_catalog_too_long_to_finish_is_not_complete(turn_on):
    reader = turn_on(FakeMusicBrainz(listed=9_000))
    reader.wait_for([JOR], 5)
    assert reader.state(JOR)["state"] == "partly"


def test_reads_are_saved_and_redone_when_old(turn_on, monkeypatch):
    reader = turn_on(fake := FakeMusicBrainz())
    reader.wait_for([JOR, JOR], 5)
    first = len(fake.calls)
    reader.wait_for([JOR], 5)
    assert len(fake.calls) == first
    monkeypatch.setattr(checked, "FRESH_SECONDS", -1)
    assert reader.state(JOR)["state"] == "partly"
    reader.wait_for([JOR], 5)
    assert len(fake.calls) > first


@pytest.mark.parametrize("recording, counts", [
    (song("New single", "a", "b", isrc=False, kind="Single"), True),
    (song("Bootleg", "a", "b", isrc=False, status="Bootleg"), False),
    (song("In a DJ mix", "a", "b", isrc=False, extra=["DJ-mix"]), False),
    (song("Radio rip", "a", "b", isrc=False, kind="Broadcast"), False),
])
def test_new_releases_count_without_an_isrc(recording, counts):
    assert bool(mb.credited_artists(recording, isrc_only=False)) is counts
    assert mb.credited_artists(recording) == []  # the shipped data and the game stay strict


def edge(name):
    return {"neighbor_name": name, "track_name": "t", "track_id": "t"}


def test_one_middle_artist_under_two_ids_is_joined(turn_on, monkeypatch):
    """The song with one side came from Spotify, the other side's from MusicBrainz."""
    store = MemoryNeighborStore()
    store.set_artist_neighbors(JOR, "album", 50, "US", {FIKE: edge("Dominic Fike")})
    turn_on(FakeMusicBrainz(songs=[song("Solo", "m-jor"), SONGS[1]]), store)
    assert compute(monkeypatch, failure("NO_PATH")).json()["steps"] == 2


def test_a_shared_name_alone_does_not_join_two_artists():
    data = mb.Collaborations()
    data.artists = {"x": {"name": "Khalid", "spotify": [], "read": None},
                    "y": {"name": "Remi Wolf", "spotify": [REMI], "read": None}}
    data.pairs = {("x", "y"): {"song": "s", "recording": "r", "artists": 2, "date": ""}}
    stranger = {JOR: {"k1": edge("Khalid")}}
    assert "mb:x" in mb.add_to(dict(stranger), data)[REMI]
    friend = {REMI: {"k1": edge("Khalid")}, JOR: {REMI: edge("Remi Wolf")}}
    assert "mb:x" not in mb.add_to(friend, data)[REMI]


def test_saved_reads_reach_the_graph_but_not_the_game(turn_on, monkeypatch):
    turn_on().wait_for([JOR, REMI], 5)
    assert load_cached_graph(MemoryNeighborStore()).bfs_from(REMI).distance(JOR) == 2
    monkeypatch.setattr(api, "get_config", lambda: type("C", (), {"provider": "spotify"})())
    assert api._game_neighbor_maps() == {}


def test_check_endpoint_answers_by_name(turn_on, monkeypatch):
    turn_on()
    monkeypatch.setattr(api.limiter, "enabled", False)
    client = TestClient(api.app)
    body = client.post("/api/check", json={"source": "jorjiana", "target": "Remi Wolf"}).json()
    assert body["steps"] == 2 and body["coverage"]["checked"]
    assert client.post("/api/check", json={"source": "Nobody", "target": "Remi Wolf"}).status_code == 404


def test_no_route_does_not_exit_the_server(monkeypatch):
    monkeypatch.setattr("drake_number.cli.shortest_path", lambda **_: (None, {"nodes_visited": 1}))
    assert _compute_widening("a", "b", "A", "B", 6, 10, json_mode=True)[0] is None
    with pytest.raises(SystemExit):
        _compute_widening("a", "b", "A", "B", 6, 10)


# ----- the answer key -----
def test_answer_key_is_well_formed():
    pairs = answer_key.load()
    assert len(pairs) == answer_key.PAIRS == len({frozenset(p[:2]) for p in pairs})
    assert any(p[:3] == ("Jorjiana", "Remi Wolf", 2) for p in pairs)
    assert pairs == answer_key.load()


def test_score_counts_longer_answers_and_errors_as_misses():
    pairs = [answer_key.Pair("A", "B", 2, "x"), answer_key.Pair("C", "D", 1, "y"), answer_key.Pair("E", "F", 1, "z")]

    def ask(pair):
        if pair.source == "E":
            raise RuntimeError("busy")
        return {"steps": 1 if pair.source == "A" else 5, "coverage": {"checked": pair.source == "C", "artists": []}}

    result = answer_key.score(pairs, ask, log=lambda _: None)
    assert (result["right"], result["total"], len(result["misses"]), len(result["false_checks"])) == (1, 3, 2, 1)
    assert "33%" in answer_key.report(result)


def test_scorer_runs_the_same_steps_as_the_site(monkeypatch):
    monkeypatch.setattr(checked, "_reader", None)
    monkeypatch.setattr(mb, "Client", lambda **_: FakeMusicBrainz())
    got = answer_key.ask_here()(answer_key.Pair("Jorjiana", "Remi Wolf", 2, ""))
    assert got["steps"] == 2 and got["coverage"]["checked"]
