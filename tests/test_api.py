"""The site's API: artist search, routes and limits. MusicBrainz is faked; sample data is in test_api_mock_provider."""
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient

from drake_number import api, checked, musicbrainz as mb
from test_checked import FakeMusicBrainz, JOR, REMI, ship, turn_on  # noqa: F401  (fixture)


@pytest.fixture
def client():
    return TestClient(api.app)


def test_the_site_does_not_load_any_spotify_code():
    """Spotify's terms don't allow a saved database of their data, or games. Keep it out of the server."""
    code = "import sys, drake_number.api; print([m for m in sys.modules if 'spotify' in m or m.endswith(('.cli', '.bfs'))])"
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "[]"


# ----- finding an artist -----
def search(client, q, **params):
    return client.get("/api/search", params={"q": q, **params}).json()


def test_known_artists_are_suggested_without_asking_anyone(turn_on, client):
    ship(("m-jor", "m-fike"), ("m-fike", "m-remi"))
    turn_on(fake := FakeMusicBrainz())
    assert [a["name"] for a in search(client, "dominic fike")] == ["Dominic Fike"]
    assert [a["name"] for a in search(client, "wo")] == []  # too short to look inside names
    assert fake.calls == []


def test_suggestions_put_exact_then_best_connected_first(turn_on, client):
    ship(("Drakeo", "x"), ("Drakeo", "y"), ("Drake", "x"), ("Nick Drake", "x"), ("Mandrake", "x"))
    turn_on()
    assert [a["name"] for a in search(client, "drake")] == ["Drake", "Drakeo", "Nick Drake"]


def test_someone_new_is_found_on_musicbrainz_with_a_note(turn_on, client):
    turn_on(fake := FakeMusicBrainz())
    fake.renamed = [{"id": "m-other", "name": "Remi Wolf", "disambiguation": "German DJ", "aliases": []}]
    found = search(client, "remi wolf")
    assert [(a["name"], a["note"]) for a in found] == [("Remi Wolf", ""), ("Remi Wolf", "German DJ")]
    search(client, "Remi  Wolf")
    assert fake.calls.count("artist") == 1  # remembered


def test_a_name_search_makes_no_second_request_for_the_name(turn_on, client):
    turn_on(fake := FakeMusicBrainz())
    picked = search(client, "remi wolf")[0]["id"]
    assert client.get(f"/api/artist/{picked}").json()["name"] == "Remi Wolf"
    assert fake.calls == ["artist"]


def test_search_still_offers_known_artists_when_musicbrainz_is_down(turn_on, client):
    ship(("m-jor", "m-remi"))
    turn_on(FakeMusicBrainz(down=True))
    assert [a["name"] for a in search(client, "remi")] == ["Remi Wolf"]


def test_an_empty_search_is_refused(client):
    assert client.get("/api/search", params={"q": "  "}).status_code == 400


# ----- links people have shared -----
def test_an_old_spotify_id_link_still_works(turn_on, client):
    turn_on()
    assert client.get(f"/api/artist/{REMI}").json() == {"id": "mb:m-remi", "name": "Remi Wolf", "image_url": None}


def test_an_unknown_id_says_so(turn_on, client):
    turn_on()
    reply = client.get("/api/artist/" + "x" * 22)
    assert reply.status_code == 404 and reply.json()["code"] == "ARTIST_NOT_FOUND"
    body = client.post("/api/compute", json={"source": {"id": "x" * 22}, "target": {"id": REMI}}).json()
    assert body["code"] == "ARTIST_NOT_FOUND"


def test_a_mb_link_works_after_the_artist_gets_a_spotify_id(turn_on, client):
    ship(("m-jor", "m-fike"), ("m-fike", "m-remi"))
    turn_on()
    routes = client.get("/api/routes", params={"source": "mb:m-jor", "target": "mb:m-remi"}).json()
    assert routes["steps"] == 2
    assert client.get("/api/drake-number/mb:m-jor", params={"target": "mb:m-remi"}).json()["drake_number"] == 2


# ----- routes -----
def compute(client, source, target):
    return client.post("/api/compute", json={"source": source, "target": target})


def test_routes_by_name(turn_on, client):
    turn_on()
    assert compute(client, {"name": "Jorjiana"}, {"name": "Remi Wolf"}).json()["steps"] == 2


def test_the_target_is_drake_unless_said(turn_on, client):
    ship(("m-jor", "Drake"))
    turn_on()
    assert client.post("/api/compute", json={"source": {"id": JOR}}).json()["target"]["name"] == "Drake"


def test_a_song_together_needs_no_waiting(turn_on, client):
    ship(("m-jor", "m-remi"))
    turn_on(fake := FakeMusicBrainz())
    body = compute(client, {"id": JOR}, {"id": REMI}).json()
    assert body["steps"] == 1 and body["coverage"]["checked"] and fake.calls == []


def test_missing_and_same_artists_are_refused(turn_on, client):
    ship(("m-jor", "m-remi"))
    turn_on()
    assert compute(client, {}, {"id": REMI}).status_code == 400
    assert compute(client, {"id": JOR}, {"id": "mb:m-jor"}).json()["code"] == "SAME_ARTIST"


def test_a_slow_check_answers_with_the_best_so_far(turn_on, client, monkeypatch):
    ship(("m-jor", "m-fike"), ("m-fike", "m-x"), ("m-x", "m-remi"))
    reader = turn_on()
    never = checked.Check()
    monkeypatch.setattr(reader, "check", lambda a, b: reader._running.setdefault(mb._pair(a, b), never))
    monkeypatch.setattr(api, "KNOWN_SECONDS", 0.05)
    body = compute(client, {"id": JOR}, {"id": REMI}).json()
    assert body["steps"] == 3 and body["coverage"]["state"] == "checking"


def test_one_visitor_cannot_take_every_place(turn_on, client):
    turn_on()
    api._searching["testclient"] = api.MAX_SEARCHES_PER_VISITOR
    try:
        reply = compute(client, {"id": JOR}, {"id": REMI})
    finally:
        api._searching.clear()
    assert reply.status_code == 429 and reply.json()["code"] == "COMPUTE_BUSY"
    assert compute(client, {"id": JOR}, {"id": REMI}).status_code == 200
    assert not api._searching  # places are given back


def test_too_many_requests_are_refused(client, monkeypatch):
    monkeypatch.setattr(api.limiter, "enabled", True)
    api.limiter.reset()
    codes = [client.post("/api/compute", json={"source": {}}).status_code for _ in range(21)]
    api.limiter.reset()
    assert codes[0] == 400 and codes[-1] == 429


def test_saved_artists_counts_only_what_searches_found(turn_on, client):
    ship(("m-jor", "Drake"))
    turn_on()
    count = lambda: client.get("/api/drake-number/" + JOR).json()["saved_artists"]
    assert count() == 0
    compute(client, {"id": JOR}, {"id": REMI})
    assert count() > 0


def test_health(client):
    assert client.get("/api/health").json()["status"] == "ok"
