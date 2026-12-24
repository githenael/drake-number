"""The MusicBrainz importer and how its data joins the graph. No network."""
from datetime import date

import pytest

from drake_number import musicbrainz as mb
from drake_number.graph import load_cached_graph
from drake_number.storage_memory import MemoryNeighborStore

DRAKE, SZA, WIZKID = "m-drake", "m-sza", "m-wizkid"
DRAKE_SPOTIFY, SZA_SPOTIFY = "3TVXtAsR1Inumwj472S9r4", "7tYKF4w9nC0nq9CsPZTHyP"
NAMES = {DRAKE: "Drake", SZA: "SZA", WIZKID: "Wizkid"}


def song(title, *artists, isrcs=("X",), join=" feat. ", released="2020", **extra):
    return {
        "id": "r-" + title, "title": title, "isrcs": list(isrcs), "first-release-date": released,
        "artist-credit": [
            {"joinphrase": join, "artist": {"id": a, "name": NAMES.get(a, a)}} for a in artists
        ],
        **extra,
    }


class FakeClient:
    """Answers like MusicBrainz from a dict of songs."""

    search_down = False

    def __init__(self, songs, links=None):
        self.songs, self.links, self.calls = songs, links or {}, []

    def fetch(self, path, **params):
        self.calls.append((path, params))
        if path == "artist":
            return {"artists": [{"id": m, "name": n} for m, n in NAMES.items()]}
        if path == "recording":
            searching = "query" in params
            who = params["query"].split()[0].removeprefix("arid:") if searching else params["artist"]
            mine = [s for s in self.songs if who in [c["artist"]["id"] for c in s["artist-credit"]]
                    and not (searching and (not s["isrcs"] or s.get("video")))]
            if searching and self.search_down:
                raise RuntimeError("HTTP 400")
            start = params["offset"]
            return {"recordings": mine[start:start + params["limit"]],
                    "count" if searching else "recording-count": len(mine)}
        mbid = path.split("/")[1]
        if mbid not in NAMES:
            return None
        return {"id": mbid, "name": NAMES[mbid], "relations": [
            {"ended": False, "url": {"resource": f"https://open.spotify.com/artist/{s}"}}
            for s in self.links.get(mbid, [])]}


def crawl(songs, seeds=(DRAKE,), links=None, **options):
    data = mb.Collaborations()
    crawler = mb.Crawler(data, FakeClient(songs, links), today=date(2026, 12, 24), **options)
    for s in seeds:
        data.artists[s] = {"name": NAMES[s], "spotify": [], "read": None}
    while (mbid := crawler.next_artist(seeds)) is not None:
        crawler.read_artist(mbid)
    return data, crawler


@pytest.mark.parametrize("recording, why", [
    (song("Bootleg", DRAKE, SZA, isrcs=()), "no ISRC"),
    (song("Clip", DRAKE, SZA, video=True), "a video"),
    (song("Mashup", DRAKE, SZA, join=" vs. "), "two songs mixed together"),
    (song("Hotline Bling / pick up the phone", DRAKE, SZA), "a medley"),
    (song("Solo", DRAKE), "one artist"),
    (song("Everyone", *[f"m-{i}" for i in range(11)]), "too many artists"),
    (song("Comp", DRAKE, mb.VARIOUS_ARTISTS), "Various Artists"),
])
def test_recordings_that_do_not_count(recording, why):
    assert mb.credited_artists(recording) == [], why


def test_crawl_moves_outward_and_reads_every_page():
    filler = [song(f"Solo {i}", DRAKE) for i in range(150)]
    data, crawler = crawl(filler + [song("Slime You Out", DRAKE, SZA), song("Far", SZA, WIZKID)])
    assert {a["name"] for a in data.artists.values() if a["read"]} == {"Drake", "SZA", "Wizkid"}
    assert len(data.pairs) == 2  # the Drake song is on page two


def test_page_limit_stops_a_huge_discography():
    _, crawler = crawl([song(f"Solo {i}", DRAKE) for i in range(500)], max_pages=2)
    assert sum(path == "recording" for path, _ in crawler.client.calls) == 2


def test_plainest_song_is_kept_for_a_pair():
    data, _ = crawl([
        song("Big One", DRAKE, SZA, WIZKID, released="2001"),
        song("Duet (Remix)", DRAKE, SZA, released="2002"),
        song("Duet", DRAKE, SZA, released="2010"),
        song("Later Duet", DRAKE, SZA, released="2015"),
        song("Trio", DRAKE, SZA, WIZKID, released="2020"),
        song("Trio Remix", DRAKE, WIZKID, released="2001"),
    ])
    assert data.pairs[mb._pair(DRAKE, SZA)]["song"] == "Duet"
    assert data.pairs[mb._pair(DRAKE, WIZKID)]["song"] == "Big One"  # not the remix, though it has fewer artists


def test_missing_artist_is_skipped_not_retried_forever():
    data, crawler = crawl([song("Ghost Song", DRAKE, "m-ghost")])
    assert crawler.failed == {"m-ghost"}
    assert len(data.pairs) == 1


def test_only_out_of_date_artists_are_read_again():
    data, _ = crawl([song("Duet", DRAKE, SZA)])
    later = mb.Crawler(data, FakeClient([]), today=date(2027, 1, 24))
    assert later.next_artist([DRAKE]) is None
    much_later = mb.Crawler(data, FakeClient([]), today=date(2027, 12, 24))
    assert much_later.next_artist([DRAKE]) in (DRAKE, SZA)


def test_seed_names_must_match():
    data = mb.Collaborations()
    crawler = mb.Crawler(data, FakeClient([]))
    assert crawler.find_seed("drake") == DRAKE
    assert crawler.find_seed("Drakeo") is None


def test_file_round_trip_is_stable(tmp_path):
    data, _ = crawl([song("Duet", DRAKE, SZA), song("Far", SZA, WIZKID)], links={SZA: [SZA_SPOTIFY]})
    path = tmp_path / "data.json"
    data.save(path)
    first = path.read_text()
    again = mb.Collaborations.load(path)
    assert again.artists == data.artists and again.pairs == data.pairs
    again.save(path)
    assert path.read_text() == first


def test_client_waits_between_requests_and_retries_when_busy():
    now, slept = [0.0], []

    def sleep(seconds):
        slept.append(seconds)
        now[0] += seconds

    replies = iter([503, 200, 200, 404])

    class Reply:
        def __init__(self, status):
            self.status_code = status

        def json(self):
            return {"ok": True}

    client = mb.Client(get=lambda *a, **k: Reply(next(replies)), sleep=sleep, clock=lambda: now[0])
    assert client.fetch("artist/x") == {"ok": True}
    before = now[0]
    assert client.fetch("artist/y") == {"ok": True}
    assert now[0] - before >= 1
    assert client.fetch("artist/z") is None


def ship(songs, links):
    data, _ = crawl(songs, links=links)
    data.save(mb.DATA_FILE)
    mb.shipped.cache_clear()


def test_shipped_data_shortens_a_cached_route():
    """SZA was 3 steps from Drake because the song they made together was missing."""
    store = MemoryNeighborStore()
    edge = lambda name: {"neighbor_name": name, "track_name": "t " + name, "track_id": "t" + name}
    store.set_artist_neighbors(SZA_SPOTIFY, "album", 50, "US", {"kendrick": edge("Kendrick Lamar")})
    store.set_artist_neighbors("kendrick", "album", 50, "US", {"future": edge("Future")})
    store.set_artist_neighbors("future", "album", 50, "US", {DRAKE_SPOTIFY: edge("Drake")})
    assert load_cached_graph(store).bfs_from(DRAKE_SPOTIFY).distance(SZA_SPOTIFY) == 3

    # Drake has two Spotify ids here; the one already in the cache must be used.
    ship([song("Slime You Out", DRAKE, SZA)], {DRAKE: ["z" * 22, DRAKE_SPOTIFY], SZA: [SZA_SPOTIFY]})
    table = load_cached_graph(store).bfs_from(DRAKE_SPOTIFY)
    assert table.distance(SZA_SPOTIFY) == 1
    assert table.path(SZA_SPOTIFY)[0]["via_track_name"] == "Slime You Out"


def test_game_uses_only_musicbrainz_outside_sample_mode(monkeypatch):
    from drake_number import api

    store = MemoryNeighborStore()
    store.set_artist_neighbors("spotify-only", "album", 50, "US",
                               {"x": {"neighbor_name": "X", "track_name": "T", "track_id": "t"}})
    monkeypatch.setattr(api, "get_neighbor_store", lambda: store)
    monkeypatch.setattr(api, "get_config", lambda: type("C", (), {"provider": "spotify"})())
    ship([song("Slime You Out", DRAKE, SZA)], {})
    assert set(api._game_neighbor_maps()) == {"mb:" + DRAKE, "mb:" + SZA}
    assert 0 <= api._track_popularity()("mb:r-Slime You Out") <= 100


def test_musicbrainz_ids_are_never_sent_to_spotify(monkeypatch):
    from drake_number import cli, provider

    asked = []
    monkeypatch.setattr(provider, "_get_artist_fn", lambda a: asked.append(a) or {"id": a, "image_url": "img-" + a})
    monkeypatch.setattr(provider, "_get_tracks_batch_fn", lambda ids: asked.extend(ids) or [])
    path = [
        {"artist_name": "A", "artist_id": "a", "next_artist_name": "B", "next_artist_id": "mb:b",
         "track_id": "mb:r1", "via_track_name": "One"},
        {"artist_name": "B", "artist_id": "mb:b", "next_artist_name": "C", "next_artist_id": "c",
         "track_id": "t2", "via_track_name": "Two"},
    ]
    _, _, steps = cli._enrich_path_with_images(path, "a", "c")
    assert "t2" in asked and not [x for x in asked if x.startswith("mb:")]
    assert steps[0]["from_artist_image_url"] == "img-a" and steps[1]["to_artist_image_url"] == "img-c"


def run_main(monkeypatch, tmp_path, client, names):
    seeds = tmp_path / "seeds.txt"
    seeds.write_text("# comment\n" + "\n".join(names) + "\n")
    monkeypatch.setattr(mb, "SEED_FILE", seeds)
    monkeypatch.setattr(mb, "Client", lambda: client)
    out = tmp_path / "out.json"
    mb.main(["--file", str(out), "--minutes", "1"])
    return mb.Collaborations.load(out)


class Flaky(FakeClient):
    requests = 0

    def __init__(self, songs, broken):
        super().__init__(songs)
        self.broken = broken

    def fetch(self, path, **params):
        if self.broken(path, params):
            raise RuntimeError("busy")
        return super().fetch(path, **params)


def test_one_failed_seed_does_not_stop_the_run(monkeypatch, tmp_path):
    client = Flaky([song("Duet", DRAKE, SZA)], lambda path, p: "Wizkid" in p.get("query", ""))
    data = run_main(monkeypatch, tmp_path, client, ["Wizkid", "Drake"])
    assert {a["name"] for a in data.artists.values() if a["read"]} == {"Drake", "SZA"}


def test_run_stops_but_keeps_its_work_when_everything_fails(monkeypatch, tmp_path):
    friends = [f"m-{i}" for i in range(9)]
    songs = [song(f"With {f}", DRAKE, f) for f in friends]
    client = Flaky(songs, lambda path, p: path.startswith("artist/m-") and path != "artist/" + DRAKE)
    data = run_main(monkeypatch, tmp_path, client, ["Drake"])
    assert len(data.pairs) == 9


def test_a_shared_name_goes_to_the_artist_we_already_know():
    class TwoKhalids(FakeClient):
        def fetch(self, path, **params):
            return {"artists": [{"id": "stranger", "name": "Khalid"}, {"id": "famous", "name": "Khalid"}]}

    data = mb.Collaborations()
    crawler = mb.Crawler(data, TwoKhalids([]))
    assert crawler.find_seed("Khalid") == "stranger"  # nothing to go on, so search order
    data.pairs[("famous", "m-sza")] = {"song": "s", "recording": "r", "artists": 2, "date": ""}
    assert crawler.find_seed("Khalid") == "famous"


def test_puzzles_only_use_the_seed_list():
    data = mb.Collaborations()
    for mbid, name, read in [("1", "JAŸ-Z", "2026"), ("2", "Some Producer", "2026"), ("3", "SZA", None),
                             ("4", "Dave", "2026"), ("5", "Dave", "2026")]:
        data.artists[mbid] = {"name": name, "spotify": [], "read": read}
    data.pairs[("1", "5")] = {"song": "s", "recording": "r", "artists": 2, "date": ""}
    assert data.well_known(["jaÿ‐z", "SZA", "Dave"]) == {"mb:1", "mb:5"}


def test_seed_list_has_no_duplicates():
    names = [mb.plain(n) for n in mb.seed_names()]
    assert len(names) == len(set(names)) > 300


def test_songs_are_still_read_when_search_is_down(monkeypatch):
    songs = [song("One", DRAKE, SZA), song("Two", DRAKE, WIZKID), song("Bootleg", DRAKE, "m-x", isrcs=())]
    normal, crawler = crawl(songs)
    assert not any("artist" in params for path, params in crawler.client.calls if path == "recording")
    monkeypatch.setattr(FakeClient, "search_down", True)
    fallback, _ = crawl(songs)
    assert fallback.pairs == normal.pairs and len(normal.pairs) == 2
