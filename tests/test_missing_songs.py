"""Regression: Jorjiana to Remi Wolf came back as 5 songs when it's 2.

Dominic Fike links them ("CITY OF STEEL" and "Photo ID"), but the first pass saved
each artist's first 50 songs and the wider passes reused that short list, so songs
further down, and features on other people's albums, were never seen.
"""
import pytest

from drake_number import bfs, cache, provider, spotify_client
from drake_number.cli import _compute_widening

NAMES = {"jor": "Jorjiana", "fike": "Dominic Fike", "remi": "Remi Wolf"}


class FakeSpotify:
    """Just enough of Spotify's API. ``albums`` maps id -> (owner, songs), a song being its artists."""

    def __init__(self, batches=True):
        self.batches = batches
        self.calls = []
        self.albums = {
            "jor-ep": ("jor", [["jor"]] * 5 + [["jor", "a1"]]),
            "fike-album": ("fike", [["fike"]] * 11 + [["fike", "jor"]]),
            "remi-singles": ("remi", [["remi", "fike"]]),
        }
        for n in range(6):  # 72 solo songs before "Photo ID"
            self.albums[f"remi-{n}"] = ("remi", [["remi"]] * 12)
        self.order = ["jor-ep", "fike-album"] + [f"remi-{n}" for n in range(6)] + ["remi-singles"]
        # a real but longer way round, all on artists' own releases
        chain = ["a1", "a2", "a3", "remi"]
        for a, b in zip(chain, chain[1:]):
            self.albums[f"{a}-{b}"] = (a, [[a, b]])
            self.order.append(f"{a}-{b}")
        self.albums["remi-0"][1][0] = ["remi", "a3"]

    def _songs(self, album):
        return [{"id": f"{album}#{i}", "name": f"{album} {i}",
                 "artists": [{"id": a, "name": NAMES.get(a, a)} for a in artists]}
                for i, artists in enumerate(self.albums[album][1])]

    def request(self, method, url, headers=None, params=None, **_):
        self.calls.append((url, dict(params or {})))
        path = url.split("/v1/")[1].split("/")
        body, status = {}, 200
        if path[0] == "artists" and path[-1] == "top-tracks":
            body = {"tracks": []}
        elif path[0] == "artists" and path[-1] == "albums":
            groups, who = params["include_groups"], path[1]
            own = [a for a in self.order if self.albums[a][0] == who]
            other = [a for a in self.order if a not in own and any(who in s for s in self.albums[a][1])]
            body = {"items": [{"id": a} for a in own + (other if "appears_on" in groups else [])], "next": None}
        elif path[0] == "artists":
            body = {"id": path[1], "name": NAMES.get(path[1], path[1]), "images": []}
        elif path == ["albums"]:
            if not self.batches:
                status = 403
            else:
                body = {"albums": [{"id": a, "images": [{"url": "cover"}], "tracks": {"items": self._songs(a), "next": None}}
                                   for a in params["ids"].split(",")]}
        elif path[0] == "albums":
            body = {"items": self._songs(path[1]), "next": None}
        elif path[0] == "tracks":
            body = {"tracks": [t for i in params["ids"].split(",") for t in self._songs(i.split("#")[0]) if t["id"] == i]}

        class Response:
            status_code, text = status, ""
            json = staticmethod(lambda: body)

        return Response


@pytest.fixture
def spotify(monkeypatch, tmp_path, request):
    from drake_number import storage_factory

    fake = FakeSpotify(batches=getattr(request, "param", True))
    monkeypatch.setattr(spotify_client, "_spotify_request", fake.request)
    monkeypatch.setattr(spotify_client, "_auth_headers", lambda: {})
    monkeypatch.setattr(provider, "_get_artist_neighbors_fn", spotify_client.get_artist_neighbors)
    monkeypatch.setattr(provider, "_get_artist_fn", spotify_client.get_artist)
    monkeypatch.setattr(provider, "_search_artist_fn", lambda *a, **k: [])
    from drake_number.storage_memory import MemoryNeighborStore

    store = MemoryNeighborStore()
    monkeypatch.setattr(storage_factory, "get_neighbor_store", lambda: store)
    return fake


@pytest.mark.parametrize("spotify", [True, False], indirect=True, ids=["albums in batches", "one at a time"])
def test_two_songs_not_five(spotify):
    path, _ = _compute_widening("jor", "remi", "Jorjiana", "Remi Wolf", 6, 20000, json_mode=True)
    assert [s["next_artist_name"] for s in path] == ["Dominic Fike", "Remi Wolf"]


def test_a_short_song_list_is_not_reused_for_a_longer_request(spotify):
    short = spotify_client.get_artist_track_ids("remi", max_tracks=1, include_groups="album,single")
    full = spotify_client.get_artist_track_ids("remi", max_tracks=400)
    assert len(short) == 1
    assert "remi-singles#0" in full


def test_solo_songs_do_not_use_up_the_limit(spotify):
    ids = spotify_client.get_artist_track_ids("remi", max_tracks=50, include_groups="album,single")
    assert "remi-singles#0" in ids and "remi-1#3" not in ids


def test_batches_need_no_separate_song_requests(spotify):
    neighbors = spotify_client.get_artist_neighbors("remi", max_tracks=400)
    assert set(neighbors) == {"fike", "a3"}
    assert neighbors["fike"]["cover_url"] == "cover"
    assert not [u for u, _ in spotify.calls if u.endswith("/tracks")]


def test_a_later_phase_hitting_a_limit_keeps_the_route(monkeypatch):
    route = [{"artist_name": c, "next_artist_name": c, "via_track_name": "", "track_id": ""} for c in "abc"]
    answers = iter([(route, {"nodes_visited": 1}), spotify_client.SpotifyRateLimited(900, "/albums")])

    def search(**_):
        answer = next(answers)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr("drake_number.cli.shortest_path", search)
    assert _compute_widening("a", "d", "A", "D", 6, 100, json_mode=True)[0] == route


def test_deadline_stops_the_search():
    read = []
    path, _ = bfs.shortest_path("a", "z", get_neighbors_fn=lambda a: read.append(a) or {}, deadline=0)
    assert path is None and read == []
