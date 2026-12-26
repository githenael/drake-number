"""The full data: building it from an export, loading it, and the routes through it. No network."""
import itertools
import random
import threading
import zipfile
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from drake_number import api, checked, full_data, musicbrainz as mb
from drake_number.world import World
from fastapi.testclient import TestClient
from test_checked import FakeMusicBrainz, song, turn_on  # noqa: F401  (fixture)


def uid(n):
    return f"00000000-0000-4000-8000-{n:012d}"


def write_export(folder, songs, artists, aliases=(), exported="2026-12-16 00:28:10+00"):
    """A tiny MusicBrainz export. ``songs``: (title, [artists], {isrc, video, type, secondary, status})."""
    t = {name: [] for name in ("artist", "artist_credit_name", "recording", "isrc", "release_group", "release", "medium",
                               "track", "release_group_secondary_type_join", "url", "l_artist_url", "artist_alias")}
    number = {name: i for i, name in enumerate(artists, 10)}
    for name, i in number.items():
        t["artist"].append([i, uid(i), name, name] + ["\\N"] * 9 + [artists[name] or "", 0, "\\N", "f", "\\N", "\\N"])
    for k, (title, who, how) in enumerate(songs, 1):
        for pos, a in enumerate(who):
            t["artist_credit_name"].append([k, pos, number[a], a, " & "])
        t["recording"].append([k, uid(1000 + k), title, k, "\\N", "", 0, "\\N", "t" if how.get("video") else "f"])
        if how.get("isrc", True):
            t["isrc"].append([k, k, "USXXX2600001", "\\N", 0, "\\N"])
        t["release_group"].append([k, uid(2000 + k), title, k, how.get("type", 1), "", 0, "\\N"])
        if how.get("secondary"):
            t["release_group_secondary_type_join"].append([k, how["secondary"], "\\N"])
        t["release"].append([k, uid(3000 + k), title, k, k, how.get("status", 1)] + ["\\N"] * 8)
        t["medium"].append([k, k, 1, 1, "", 0, "\\N", 1])
        for n in range(how.get("plays", 1)):
            t["track"].append([k * 100 + n, uid(k * 100 + n), k, k, 1, "1", title, k, "\\N", 0, "\\N", "f"])
    for a, other in aliases:
        t["artist_alias"].append([1, number[a], other] + ["\\N"] * 13)
    t.update(link_type=[], link=[], l_recording_recording=[], l_artist_recording=[])
    folder.mkdir()
    for name, rows in t.items():
        (folder / name).write_text("".join("\t".join(map(str, r)) + "\n" for r in rows))
    (folder / "TIMESTAMP").write_text(exported)
    return folder


WHO = {"Jordan Ward": None, "Smino": None, "Ravyn Lenae": None, "Dominic Fike": None, "Jorjiana": None, "Drake": "rapper",
       "Lil Yachty": None, "Clairo": None, "Loner": None, "Friend": None}
SONGS = [
    ("Think Twice", ["Jordan Ward", "Smino"], {}), ("Glitch", ["Smino", "Ravyn Lenae"], {}),
    ("Love Me Not", ["Ravyn Lenae", "Dominic Fike"], {}), ("CITY OF STEEL", ["Dominic Fike", "Jorjiana"], {"isrc": False}),
    ("Oprah's Bank Account", ["Lil Yachty", "Drake"], {"plays": 9}), ("Another Late Night", ["Drake", "Lil Yachty"], {}),
    ("Tour", ["Loner", "Friend"], {}),
    ("Bootleg", ["Drake", "Clairo"], {"isrc": False, "status": 3}), ("Megamix", ["Drake", "Jorjiana"], {"isrc": False, "secondary": 8}),
]


@pytest.fixture
def built(tmp_path):
    out = tmp_path / "built.zip"
    full_data.build(write_export(tmp_path / "export", SONGS, WHO, [("Jorjiana", "Jorji"), ("Ravyn Lenae", "Raven Lenae")]), out)
    return out


def at(w, name):
    return next(i for i in range(len(w)) if w.name(i) == name)


def test_the_export_becomes_a_world(built):
    w = World.from_file(built)
    assert w.complete and w.about["exported"].startswith("2026-12-16")
    found = w.draw(w.routes(at(w, "Jordan Ward"), at(w, "Jorjiana")))
    assert [s["via_track_name"] for s in found["path"]] == ["Think Twice", "Glitch", "Love Me Not", "CITY OF STEEL"]
    assert w.edge(at(w, "Drake"), at(w, "Lil Yachty")).strength == 200
    assert not any(w.name(i) == "Clairo" for i in range(len(w)))  # her only song with someone was a bootleg
    assert w.routes(at(w, "Drake"), at(w, "Jorjiana")) is None  # and a DJ mix isn't a song together
    assert w.note(at(w, "Drake")) == "rapper"
    for i in range(len(w)):
        assert w.index(w.id(i)) == i
    assert w.index("mb:" + uid(999)) is None and w.index("mb:junk") is None and w.index("x" * 22) is None


def test_mashups_are_not_songs_together(tmp_path):
    who = {n: None for n in ("Adele", "Future", "2Pac", "Pink Floyd", "Radiohead", "Masher", "Real", "Duo")}
    folder = write_export(tmp_path / "e", [
        ("Skyfall X Mask Off", ["Adele", "Future"], {}), ("Hold On", ["2Pac", "Pink Floyd"], {}),
        ("Wrong Prayer", ["Radiohead", "Masher"], {"isrc": False, "secondary": 7}),
        ("Listed", ["Radiohead", "Future"], {}), ("Malcolm X", ["Real", "Duo"], {})], who)
    (folder / "link_type").write_text("9\t\\N\t0\tg\trecording\trecording\tmash-up\t\tmash-up of\n")
    (folder / "link").write_text("5\t9\t\\N\n6\t8\t\\N\n")
    (folder / "l_recording_recording").write_text("1\t5\t4\t5\t0\n2\t6\t5\t4\t0\n")
    full_data.build(folder, tmp_path / "m.zip")
    w = World.from_file(tmp_path / "m.zip")
    assert sorted(w.name(i) for i in range(len(w))) == ["Duo", "Real"]


def test_people_who_were_not_there_do_not_count(tmp_path):
    who = dict.fromkeys(["Rapper", "Soul Singer", "Tiësto", "Singer", "Vocalist", "Old Pianist", "Star", "Young Thug", "Jorjiana", "Sk8star"])
    folder = write_export(tmp_path / "e", [
        ("Flip", ["Rapper", "Soul Singer"], {}),  # samples song 2
        ("Old Song", ["Soul Singer"], {}),
        ("Hit (Tiësto remix)", ["Singer", "Tiësto"], {}),
        ("Hit (Vocalist remix)", ["Singer", "Vocalist"], {}),  # a new verse
        ("Interlude", ["Star", "Old Pianist"], {}),
        ("Biggest Since Michael Jack", ["Young Thug", "Jorjiana", "Sk8star"], {})], who)
    names = list(who)
    rows = [line.split("\t") for line in (folder / "artist").read_text().splitlines()]
    rows[names.index("Old Pianist")][10] = "1"  # a person
    rows[names.index("Old Pianist")][7], rows[names.index("Star")][4], rows[names.index("Star")][10] = "1977", "1988", "1"
    (folder / "artist").write_text("".join("\t".join(r) + "\n" for r in rows))
    (folder / "link_type").write_text("1\t\\N\t0\tg\trecording\trecording\tsamples material\t\t\n"
                                      "2\t\\N\t0\tg\tartist\trecording\tvocal\t\t\n")
    (folder / "link").write_text("1\t1\t\\N\n2\t2\t\\N\n")
    (folder / "l_recording_recording").write_text("1\t1\t1\t2\t0\n")
    (folder / "l_artist_recording").write_text(f"1\t2\t{10 + names.index('Vocalist')}\t4\t0\n")
    full_data.build(folder, tmp_path / "m.zip")
    w = World.from_file(tmp_path / "m.zip")
    pairs = {frozenset((w.name(i), w.name(j))) for i in range(len(w)) for j in w._around(i)}
    assert pairs == {frozenset(p) for p in [("Singer", "Vocalist"), ("Jorjiana", "Sk8star")]}


def test_artists_show_the_name_people_look_for(tmp_path):
    folder = write_export(tmp_path / "e", [("Song", ["ሙላቱ አስታጥቄ", "Duo"], {})], {"ሙላቱ አስታጥቄ": "vibraphone", "Duo": None})
    (folder / "artist_alias").write_text("1\t10\tMulatu Astatke\ten\t0\t\\N\t1\tAstatke, Mulatu" + "\t\\N" * 6 + "\tt\tf\n")
    full_data.build(folder, tmp_path / "m.zip")
    w = World.from_file(tmp_path / "m.zip")
    i, = w.find("mulatu", 5)
    assert w.name(i) == "Mulatu Astatke" and w.note(i) == "ሙላቱ አስታጥቄ, vibraphone" and w.find("ሙላቱ", 5) == [i]


def test_names_other_names_and_later_words_are_found(built):
    w = World.from_file(built)
    names = lambda text: [w.name(i) for i in w.find(text, 5)]
    assert names("raven len") == ["Ravyn Lenae"] == names("lenae")
    assert names("jorj") == ["Jorjiana"]
    assert names("dr")[0] == "Drake" and names("") == [] and names("zzz") == []
    assert [w.name(i) for i in w.find_exact("raven lenae")] == ["Ravyn Lenae"]


def test_routes_are_the_shortest_and_none_is_missed():
    """Against a plain search of every route, on random graphs."""
    rng = random.Random(7)
    for _ in range(60):
        n = rng.randint(4, 14)
        data = mb.Collaborations()
        data.artists = {str(i): {"name": f"A{i}", "spotify": [], "read": None} for i in range(n)}
        for a, b in itertools.combinations(map(str, range(n)), 2):
            if rng.random() < 0.22:
                data.pairs[mb._pair(a, b)] = {"song": f"{a}-{b}", "recording": "r", "artists": 2, "date": ""}
        w = World.from_collaborations(data)
        near = {i: set(w._around(i)) for i in range(n)}
        for s, t in itertools.permutations(range(n), 2):
            routes, seen, line = [], {s}, [[s]]
            while line and not routes:
                line = [p + [v] for p in line for v in near[p[-1]] if v not in seen]
                seen |= {p[-1] for p in line}
                routes = [p for p in line if p[-1] == t]
            got = w.routes(s, t)
            if not routes:
                assert got is None
                continue
            drawn = w.draw(got, per_step=3)
            assert drawn["steps"] == len(routes[0]) - 1 and drawn["route_count"] == len(routes)
            chain = [w.index(p["artist_id"]) for p in drawn["path"]] + [t]
            assert chain in routes
            for x in drawn["songs"]:  # nothing drawn is a dead end
                assert x["step"] == 0 or any(l["to"] == x["id"] for l in drawn["links"])
                assert x["step"] == drawn["steps"] - 1 or any(l["from"] == x["id"] for l in drawn["links"])


def test_the_strongest_route_is_the_cheapest():
    """Against Bellman-Ford, on random graphs where pairs have made different numbers of songs."""
    rng = random.Random(11)
    longer = 0
    for _ in range(80):
        n = rng.randint(4, 16)
        data = mb.Collaborations()
        data.artists = {str(i): {"name": f"A{i}", "spotify": [], "read": None} for i in range(n)}
        for a, b in itertools.combinations(map(str, range(n)), 2):
            if rng.random() < 0.3:
                data.pairs[mb._pair(a, b)] = {"song": f"{a}-{b}", "recording": "r", "artists": 2, "date": ""}
        w = World.from_collaborations(data)
        songs = {frozenset((i, j)): rng.choice([10, 25, 100, 300, 900]) for i in range(n) for j in w._around(i)}
        w._extra = {i: [e._replace(strength=songs[frozenset((i, e.to))]) for e in edges] for i, edges in w._extra.items()}
        cost = lambda i, j: 1 + 100 / songs[frozenset((i, j))]
        s, t = rng.sample(range(n), 2)
        far = {s: 0.0}
        for _ in range(n):
            for i in list(far):
                for j in w._around(i):
                    far[j] = min(far.get(j, 1e9), far[i] + cost(i, j))
        line = w.strongest(s, t)
        if t not in far:
            assert line is None
            continue
        chain = [u for u, _ in line] + [t]
        assert chain[0] == s and all(e.to == v for (_, e), v in zip(line, chain[1:]))
        assert sum(cost(u, e.to) for u, e in line) == pytest.approx(far[t])
        longer += len(line) > w.distance(s, t)
    assert longer > 5  # and it isn't just the shortest route again


def test_the_strongest_route_through_the_api(turn_on, tmp_path, monkeypatch):
    who = dict.fromkeys(["Me", "You", "Stranger", "Pal", "Buddy"])
    songs = [("Posse", ["Me", "Stranger", "x", "y"], {}), ("Posse 2", ["Stranger", "You", "x", "y"], {})]
    for a, b in (("Me", "Pal"), ("Pal", "Buddy"), ("Buddy", "You")):
        songs += [(f"{a} {b} {title}", [a, b], {}) for title in ("one", "two", "three", "four")]
    songs += [("Me Pal one (remix)", ["Me", "Pal"], {}), ("Me Pal one (live)", ["Me", "Pal"], {})]
    who.update(x=None, y=None)
    full_data.build(write_export(tmp_path / "e", songs, who), tmp_path / "s.zip")
    turn_on(FakeMusicBrainz([]))
    use(tmp_path / "s.zip", monkeypatch, tmp_path)
    w = checked.world()
    assert w.edge(at(w, "Me"), at(w, "Pal")).strength == 400  # a remix or live version isn't another song
    ids = {"source": w.id(at(w, "Me")), "target": w.id(at(w, "You"))}
    body = TestClient(api.app).get("/api/strongest", params=ids).json()
    assert [s["to_artist"] for s in body["path"]] == ["Pal", "Buddy", "You"]
    assert {s["bond"] for s in body["path"]} == {"strong"}
    assert w.distance(at(w, "Me"), at(w, "You")) == 2  # through a stranger
    assert TestClient(api.app).get("/api/strongest", params={**ids, "target": "mb:junk"}).status_code == 404


def test_the_likelier_collaborator_is_chosen():
    """Between equally short routes, take people who work together often and whom people know."""
    data = mb.Collaborations()
    fans = [f"f{i}" for i in range(20)]
    data.artists = {a: {"name": a, "spotify": [], "read": None} for a in ["me", "you", "unknown", "famous", *fans]}
    links = [("me", "unknown"), ("unknown", "you"), ("me", "famous"), ("famous", "you")] + [("famous", f) for f in fans]
    data.pairs = {mb._pair(*p): {"song": "s", "recording": "r", "artists": 2, "date": ""} for p in links}
    w = World.from_collaborations(data)
    assert w.draw(w.routes(w.index("mb:me"), w.index("mb:you")))["path"][0]["next_artist_name"] == "famous"


def test_a_real_duet_beats_a_crowded_credit(tmp_path):
    crowd = ["Famous", "me", "you", "x", "y"]
    songs = [("Posse", crowd[:2] + ["x", "y", "z"], {}), ("Posse 2", ["Famous", "you", "x2", "y2", "z2"], {}),
             ("Duet", ["me", "Friend"], {}), ("Duet 2", ["Friend", "you"], {})]
    who = {n: None for song in songs for n in song[1]}
    full_data.build(write_export(tmp_path / "e", songs, who), tmp_path / "x.zip")
    w = World.from_file(tmp_path / "x.zip")
    assert w.draw(w.routes(at(w, "me"), at(w, "you")))["path"][0]["next_artist_name"] == "Friend"


# ----- the site, with the export loaded -----
def use(built, monkeypatch, tmp_path):
    monkeypatch.setattr(checked, "_full", World.from_file(built))
    monkeypatch.setattr(checked, "_world", (None, None))


def ask(a, b):
    w = checked.world()
    return TestClient(api.app).post("/api/compute", json={
        "source": {"id": a if a.startswith("mb:") else w.id(at(w, a))}, "target": {"id": w.id(at(w, b))}})


def test_jordan_ward_to_jorjiana_even_when_musicbrainz_is_down(turn_on, built, monkeypatch, tmp_path):
    turn_on(FakeMusicBrainz(down=True))
    use(built, monkeypatch, tmp_path)
    body = ask("Jordan Ward", "Jorjiana").json()
    assert body["steps"] == 4
    assert body["coverage"] == {"checked": True, "state": "checked", "missing": [], "as_of": "2026-12-16"}


def test_one_reply_has_the_answer_and_the_map(turn_on, built, monkeypatch, tmp_path):
    """And a name typed without picking from the list still works, even misspelled."""
    turn_on(FakeMusicBrainz(down=True))
    use(built, monkeypatch, tmp_path)
    body = TestClient(api.app).post("/api/compute", json={"source": {"name": "raven lenae"}, "target": {"name": "jorjiana"}}).json()
    assert body["source"]["name"] == "Ravyn Lenae" and body["steps"] == 2 == body["routes"]["steps"]
    assert len(body["routes"]["songs"]) == 2


def test_visitors_have_separate_limits(turn_on, built, monkeypatch, tmp_path):
    """Behind Railway's proxy everyone arrives from the same address."""
    turn_on(FakeMusicBrainz())
    use(built, monkeypatch, tmp_path)
    api.limiter.reset()
    monkeypatch.setattr(api.limiter, "enabled", True)
    client = TestClient(api.app)
    codes = [client.get("/api/search?q=dr", headers={"X-Real-IP": "203.0.113.1"}).status_code for _ in range(301)]
    assert codes[299:] == [200, 429]
    assert client.get("/api/search?q=dr", headers={"X-Real-IP": "203.0.113.2"}).status_code == 200
    api.limiter.reset()


def test_two_artists_nothing_connects_is_a_settled_answer(turn_on, built, monkeypatch, tmp_path):
    turn_on(FakeMusicBrainz([]))
    use(built, monkeypatch, tmp_path)
    reply = ask("Loner", "Drake")
    assert reply.status_code == 404 and reply.json()["coverage"]["checked"]


def test_songs_since_the_export_are_found_for_next_time(turn_on, built, monkeypatch, tmp_path):
    new = song("Brand new", "a", "b")
    new["artist-credit"][0]["artist"].update(id=uid(10), name="Jordan Ward")
    new["artist-credit"][1]["artist"].update(id=uid(14), name="Jorjiana")
    new["first-release-date"] = "2026-12-20"
    reader = turn_on(FakeMusicBrainz([new]))
    use(built, monkeypatch, tmp_path)
    a, b = "mb:" + uid(10), "mb:" + uid(14)
    reader.check(a, b).done.wait(5)
    assert ask("Jordan Ward", "Jorjiana").json()["steps"] == 1
    assert reader.check(a, b) is None  # asked once a day
    use(built, monkeypatch, tmp_path)  # a restart keeps what was found
    assert ask("Jordan Ward", "Jorjiana").json()["steps"] == 1


def test_the_export_overrules_older_finds(turn_on, built, monkeypatch, tmp_path):
    turn_on()
    use(built, monkeypatch, tmp_path)
    data = mb.Collaborations()
    data.artists = {uid(10): {"name": "Jordan Ward", "spotify": [], "read": None}, uid(14): {"name": "Jorjiana", "spotify": [], "read": None}}
    data.pairs = {(uid(10), uid(14)): {"song": "Mashup", "recording": "r", "artists": 2, "date": "2015"}}
    checked._save(data)
    use(built, monkeypatch, tmp_path)
    assert ask("Jordan Ward", "Jorjiana").json()["steps"] == 4


def test_someone_newer_than_the_export_is_read(turn_on, built, monkeypatch, tmp_path):
    debut = song("Debut", "m-jor", "x")
    debut["artist-credit"][1]["artist"].update(id=uid(10), name="Jordan Ward")
    turn_on(FakeMusicBrainz([debut]))
    use(built, monkeypatch, tmp_path)
    body = ask("mb:m-jor", "Smino").json()
    assert body["steps"] == 2 and body["coverage"]["checked"]


def test_one_failure_does_not_end_the_check(turn_on):
    """MusicBrainz is busy for the first requests; the route is still found."""
    class Busy(FakeMusicBrainz):
        def fetch(self, path, **params):
            if path == "recording" and len([c for c in self.calls if c == "recording"]) < 2:
                self.calls.append(path)
                raise RuntimeError("HTTP 503")
            return super().fetch(path, **params)

    turn_on(Busy())
    body = TestClient(api.app).post("/api/compute", json={"source": {"id": "j" * 22}, "target": {"id": "r" * 22}}).json()
    assert body["steps"] == 2


def test_download_replaces_only_with_good_data(built, tmp_path, monkeypatch):
    import requests
    reply = {"body": built.read_bytes(), "etag": '"1"'}

    class Host(BaseHTTPRequestHandler):
        def do_GET(self):
            same = self.headers.get("If-None-Match") == reply["etag"]
            self.send_response(304 if same else 200)
            self.send_header("ETag", reply["etag"])
            self.end_headers()
            if not same:
                self.wfile.write(reply["body"])

        def log_message(self, *a):
            pass

    monkeypatch.undo()  # this test talks to its own local server
    server = HTTPServer(("127.0.0.1", 0), Host)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    url, path = f"http://127.0.0.1:{server.server_port}/x.zip", tmp_path / "have.zip"
    try:
        assert checked.download_full_data(url, path).complete
        assert checked.download_full_data(url, path) is None  # nothing newer
        reply["etag"] = '"1b"'
        assert checked.download_full_data(url, path, load=False) is None and path.with_suffix(".etag").read_text() == '"1b"'
        reply.update(body=b"half a file", etag='"2"')
        with pytest.raises(zipfile.BadZipFile):
            checked.download_full_data(url, path)
        assert World.from_file(path).complete
    finally:
        server.shutdown()
    assert requests


def test_a_small_server_keeps_the_small_data(turn_on, built, monkeypatch):
    turn_on()
    monkeypatch.setenv("FULL_DATA_PATH", str(built))
    monkeypatch.setattr(checked, "memory_limit_mb", lambda: 256)
    checked.start("off")
    assert checked._full is None
    monkeypatch.setattr(checked, "memory_limit_mb", lambda: 1024)
    checked.start("off")
    assert checked.world().complete


def test_a_build_is_checked_before_it_is_published(built, capsys, monkeypatch):
    monkeypatch.setattr("drake_number.answer_key.load", lambda: [])
    monkeypatch.setattr(full_data, "MUST_CONNECT", [("Jordan Ward", "Jorjiana", 4)])
    monkeypatch.setattr(full_data, "MOST_MEMORY_MB", 10_000)
    monkeypatch.setattr(full_data, "MUST_NOT_SHARE_A_SONG", [("Drake", "Jorjiana")])
    monkeypatch.setattr(full_data, "MUST_SHARE_A_SONG", [("Drake", "Lil Yachty")])
    assert full_data.main(["check", str(built)]) == 0
    assert "Think Twice > Smino" in capsys.readouterr().out
    monkeypatch.setattr(full_data, "MUST_CONNECT", [("Drake", "Jorjiana", 4)])
    assert full_data.main(["check", str(built)]) == 1
