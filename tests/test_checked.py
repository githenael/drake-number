"""Reading picked artists from MusicBrainz, and saying how sure an answer is. No network."""
import re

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
    renamed = ()

    def __init__(self, songs=SONGS, listed=None, down=False):
        self.songs, self.listed, self.down, self.calls, self.asked = songs, listed, down, [], []

    def page(self, songs, offset, limit):
        return songs[offset:offset + limit]

    def fetch(self, path, **params):
        self.calls.append(path)
        if self.down:
            raise RuntimeError("HTTP 503")
        if path == "url":
            who = [m for m, s in LINKS.items() if params["resource"].endswith(s)]
            return {"relations": [{"artist": {"id": who[0], "name": NAMES[who[0]]}}]} if who else None
        if path == "artist":
            wanted = mb.plain(params["query"].split('"')[1])
            return {"artists": [{"id": m, "name": n} for m, n in NAMES.items() if mb.plain(n) == wanted]
                    + [a for a in self.renamed if wanted in [mb.plain(x["name"]) for x in [a, *a["aliases"]]]]}
        if path == "recording":
            who, *others = re.findall(r"arid:([\w-]+)", params["query"])
            others += [m for m, n in NAMES.items() if f'artistname:"{n}"' in params["query"]]
            self.asked.append((who, *others))
            credits = lambda s: [c["artist"]["id"] for c in s["artist-credit"]]
            mine = [s for s in self.songs if who in credits(s) and (not others or set(others) & set(credits(s)))]
            if span := re.search(r"firstreleasedate:\[(\d\S+) TO (\S+)\]", params["query"]):
                mine = [s for s in mine if span[1] <= s["first-release-date"] <= span[2]]
            elif "NOT firstreleasedate" in params["query"]:
                mine = [s for s in mine if not s["first-release-date"]]
            if params["offset"] + params["limit"] > 500:
                raise RuntimeError("HTTP 400 Must retrieve at most 500 search results")
            listed = len(mine) if self.listed is None or others else self.listed
            return {"recordings": self.page(mine, params["offset"], params["limit"]), "count": listed}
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
    assert reply.json()["coverage"]["state"] == "beyond"


@pytest.mark.parametrize("fake", [FakeMusicBrainz(down=True), None], ids=["down", "off"])
def test_the_search_still_answers_without_musicbrainz(turn_on, monkeypatch, fake):
    if fake:
        turn_on(fake)
    body = compute(monkeypatch, found(5)).json()
    assert body["steps"] == 5
    assert "coverage" not in body if fake is None else body["coverage"]["checked"] is False


@pytest.mark.parametrize("steps, answered, settled", [
    (1, (False, False), True), (2, (False, False), False), (2, (True, False), True),
    (3, (True, False), False), (3, (True, True), True), (4, (True, True), False), (0, (True, True), False),
])
def test_what_counts_as_settled(turn_on, monkeypatch, steps, answered, settled):
    reader = turn_on()
    monkeypatch.setattr(checked, "_answered", lambda a, b: answered)
    assert reader.coverage({"id": "mb:a"}, {"id": "mb:b"}, steps)["checked"] is settled


def run(reader, a=JOR, b=REMI):
    check = reader.check(a, b)
    if check:
        assert check.done.wait(5)
    return reader.coverage({"id": a, "name": "A"}, {"id": b, "name": "B"}, 3)


def test_only_the_smaller_catalog_is_read(turn_on):
    many = [song(f"Solo {i}", "m-remi") for i in range(50)]
    turn = turn_on(fake := FakeMusicBrainz(SONGS + many))
    assert run(turn)["checked"]
    # together?, how big is each?, read Jorjiana, then Remi Wolf's songs with Jorjiana's one collaborator
    assert fake.asked == [("m-jor", "m-remi"), ("m-jor",), ("m-remi",), ("m-jor",), ("m-remi", "m-fike")]


def test_a_song_together_needs_no_more_reading(turn_on):
    turn_on(fake := FakeMusicBrainz([song("Duet", "m-jor", "m-remi")])).check(JOR, REMI).done.wait(5)
    assert fake.asked == [("m-jor", "m-remi")]


def test_a_catalog_too_long_to_finish_settles_nothing(turn_on):
    assert run(turn_on(FakeMusicBrainz(listed=9_000)))["state"] == "failed"


@pytest.mark.parametrize("bad_reads, settled", [(1, True), (9, False)])
def test_songs_lost_between_pages_are_noticed(turn_on, bad_reads, settled):
    """The second page repeats the first instead of showing the song that matters."""
    class Shuffles(FakeMusicBrainz):
        reads = 0

        def page(self, songs, offset, limit):
            self.reads += bool(offset)
            return songs[:limit] if offset and self.reads <= bad_reads else super().page(songs, offset, limit)

    solo = [song(f"Solo {i}", "m-jor") for i in range(120)]
    more = [song(f"Other {i}", "m-remi") for i in range(130)]
    got = run(turn_on(Shuffles(solo + SONGS + more)))
    assert got["checked"] is settled
    assert (("m-fike", "m-jor") in checked.current().pairs) is settled


def test_a_catalog_over_the_search_limit_is_read_by_year(turn_on):
    def many(who, total):
        songs = [song(f"{who} {i}", who) for i in range(total)]
        for i, s in enumerate(songs):
            s["first-release-date"] = str(2000 + i % 25) if i % 50 else ""  # year only, or unknown
        return songs

    old = song("Buried", "m-jor", "m-fike")
    old["first-release-date"] = "2013"
    reader = turn_on(FakeMusicBrainz(many("m-jor", 700) + [old, SONGS[1]] + many("m-remi", 800)))
    assert run(reader)["checked"]
    assert ("m-fike", "m-jor") in checked.current().pairs


def test_what_was_found_before_a_failure_is_kept(turn_on):
    class Breaks(FakeMusicBrainz):
        def fetch(self, path, **params):
            if params.get("offset"):
                raise RuntimeError("HTTP 503")
            return super().fetch(path, **params)

    assert run(turn_on(Breaks(listed=150)))["checked"] is False
    assert ("m-fike", "m-jor") in checked.current().pairs


def test_checks_are_saved_and_redone_when_old(turn_on, monkeypatch):
    reader = turn_on(fake := FakeMusicBrainz())
    assert run(reader)["checked"]
    first = len(fake.calls)
    assert reader.check(REMI, JOR) is None and len(fake.calls) == first
    monkeypatch.setattr(checked, "FRESH_SECONDS", -1)
    assert run(reader)["checked"] is False
    assert len(fake.calls) > first


def test_an_artist_musicbrainz_lacks_is_named(turn_on):
    got = run(turn_on(), JOR, "x" * 22)
    assert got == {"checked": False, "state": "not_listed", "missing": ["B"]}


@pytest.mark.parametrize("recording, counts", [
    (song("New single", "a", "b", isrc=False, kind="Single"), True),
    (song("Bootleg", "a", "b", isrc=False, status="Bootleg"), False),
    (song("In a DJ mix", "a", "b", isrc=False, extra=["DJ-mix"]), False),
    (song("Radio rip", "a", "b", isrc=False, kind="Broadcast"), False),
])
def test_new_releases_count_without_an_isrc(recording, counts):
    assert bool(mb.credited_artists(recording, isrc_only=False)) is counts
    assert mb.credited_artists(recording) == []  # the shipped data and the game stay strict


def test_a_renamed_artist_beats_a_namesake(turn_on, monkeypatch):
    """Miley Cyrus is filed under MILEY, and someone else is filed under Miley Cyrus."""
    data = mb.Collaborations()
    data.artists = {"m-real": {"name": "MILEY", "spotify": [], "read": None},
                    "m-jor": {"name": "Jorjiana", "spotify": [JOR], "read": None}}
    data.pairs = {("m-jor", "m-real"): {"song": "s", "recording": "r", "artists": 2, "date": ""}}
    data.save(mb.DATA_FILE)
    mb.shipped.cache_clear()
    fake = FakeMusicBrainz()
    fake.renamed = [{"id": "m-namesake", "name": "Miley Cyrus", "aliases": []},
                    {"id": "m-real", "name": "MILEY", "aliases": [{"name": "Miley Cyrus"}]}]
    assert turn_on(fake).find_by_name("Miley Cyrus", 5) == "mb:m-real"
    # The search returns ten people at most, and the right one may not be among them.
    fake.renamed = [{"id": "m-stranger", "name": "Miley", "aliases": []}]
    assert turn_on(fake).find_by_name("MILEY", 5) == "mb:m-real"
    assert turn_on(FakeMusicBrainz(down=True)).find_by_name("MILEY", 5) == "mb:m-real"


def test_a_match_by_name_alone_is_never_called_checked(turn_on):
    reader = turn_on()
    reader._name_of = lambda _: "Remi Wolf"
    got = run(reader, JOR, "x" * 22)
    assert got == {"checked": False, "state": "by_name", "missing": ["Remi Wolf"]}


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
    run(turn_on())
    assert load_cached_graph(MemoryNeighborStore()).bfs_from(REMI).distance(JOR) == 2
    monkeypatch.setattr(api, "get_config", lambda: type("C", (), {"provider": "spotify"})())
    assert api._game_neighbor_maps() == {}


def test_check_endpoint_answers_by_name(turn_on, monkeypatch):
    turn_on()
    monkeypatch.setattr(api.limiter, "enabled", False)
    client = TestClient(api.app)
    body = client.post("/api/check", json={"source": "jorjiana", "target": "Remi Wolf"}).json()
    assert body["steps"] == 2 and body["coverage"]["checked"]
    assert client.post("/api/check", json={"source": "jorjiána", "target": "remi-wolf"}).json()["steps"] == 2
    assert client.post("/api/check", json={"source": "Nobody", "target": "Remi Wolf"}).status_code == 404


def test_check_endpoint_finds_artists_known_by_their_spotify_id(turn_on, monkeypatch):
    """MusicBrainz has no Spotify link for them, and a search has saved them under their Spotify id."""
    store = MemoryNeighborStore()
    store.set_artist_neighbors(JOR, "album", 50, "US", {FIKE: edge("Dominic Fike")})
    store.set_artist_neighbors(FIKE, "album", 50, "US", {REMI: edge("Remi Wolf"), JOR: edge("Jorjiana")})
    data = mb.Collaborations()
    data.artists = {m: {"name": n, "spotify": [FIKE] if m == "m-fike" else [], "read": None} for m, n in NAMES.items()}
    data.pairs = {mb._pair("m-fike", m): {"song": "s", "recording": "r", "artists": 2, "date": ""} for m in ("m-jor", "m-remi")}
    data.save(mb.DATA_FILE)
    mb.shipped.cache_clear()
    turn_on(store=store)
    monkeypatch.setattr(api.limiter, "enabled", False)
    body = TestClient(api.app).post("/api/check", json={"source": "Jorjiana", "target": "Remi Wolf"}).json()
    assert body["steps"] == 2 and body["coverage"]["checked"]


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
    assert pairs[0][:3] == ("Jorjiana", "Remi Wolf", 2)
    nights = [answer_key.sample(pairs, 60, day) for day in range(4)]
    for night in nights:
        assert len(set(night)) == 60 and sum(p.songs == 2 for p in night) == 30
        assert {frozenset(p[:2]) for p in night[:2]} == set(answer_key.PINNED)
    assert {p for night in nights for p in night} == set(pairs)


def test_score_counts_longer_answers_and_errors_as_misses():
    pairs = [answer_key.Pair("A", "B", 2, "x"), answer_key.Pair("C", "D", 1, "y"), answer_key.Pair("E", "F", 1, "z")]

    def ask(pair):
        if pair.source == "E":
            raise RuntimeError("busy")
        return {"steps": 1 if pair.source == "A" else 5, "coverage": {"checked": pair.source == "C", "state": "x"}}

    result = answer_key.score(pairs, ask, log=lambda _: None)
    assert (result["right"], result["total"], len(result["misses"]), len(result["false_checks"])) == (1, 3, 2, 1)
    assert "33.3%" in answer_key.report(result)


def test_scorer_runs_the_same_steps_as_the_site(monkeypatch):
    monkeypatch.setattr(checked, "_reader", None)
    monkeypatch.setattr(mb, "Client", lambda **_: FakeMusicBrainz())
    got = answer_key.ask_here()(answer_key.Pair("Jorjiana", "Remi Wolf", 2, ""))
    assert got["steps"] == 2 and got["coverage"]["checked"]
