"""Every collaboration in MusicBrainz, built from its full database export.

    python -m drake_number.full_data build <folder with the extracted tables> <output file>

The export is about 7 GB, so ``.github/workflows/full-data.yml`` downloads it
and publishes the result, which is small enough to hold in memory. Core
MusicBrainz data is CC0. Genres and tags aren't used: they're published under a
non-commercial licence.

What counts as a collaboration is the same as everywhere else in the app: 2 to
10 people credited on a song that came out properly (it has an ISRC, or is on an
official album, single or EP). See ``musicbrainz.credited_artists``.
"""
from __future__ import annotations

import json
import re
import sys
import time
import zipfile
from array import array
from pathlib import Path
from typing import Any, Dict, Iterator, List, Set, Tuple

from .musicbrainz import MAX_ARTISTS_ON_SONG, VARIOUS_ARTISTS, plain

FORMAT = 1
FAME = lambda links, people, tracks: 10 * (1 + links) * (1 + people) ** 0.5 * (1 + tracks) ** 0.25
OFFICIAL = "1"
PRIMARY = {"1", "2", "3"}  # album, single, EP
PROPER_SECONDARY = {"2", "7", "9"}  # soundtrack, remix, mixtape/street
_ESCAPES = {"t": "\t", "n": " ", "r": " ", "\\": "\\", "b": "", "f": "", "v": " "}


def _text(raw: str) -> str:
    """Undo PostgreSQL's COPY escaping."""
    return raw if "\\" not in raw else re.sub(r"\\(.)", lambda m: _ESCAPES.get(m[1], m[1]), raw)


def _rows(folder: Path, table: str, columns: int) -> Iterator[List[str]]:
    """Rows of a table, split into the first ``columns`` columns and the rest."""
    with open(folder / table, encoding="utf-8", newline="\n") as f:
        for line in f:
            yield line.rstrip("\n").split("\t", columns)


def _log(started: float, message: str) -> None:
    print(f"{time.monotonic() - started:6.0f}s  {message}", flush=True)


def build(folder: Path, out: Path) -> Dict[str, int]:
    t0 = time.monotonic()

    # Who is on each credit
    names: Dict[int, Tuple[str, str, str]] = {}  # artist -> (gid, name, note)
    skip: Set[int] = set()
    for r in _rows(folder, "artist", 14):
        aid = int(r[0])
        name = _text(r[2])
        if r[1] == VARIOUS_ARTISTS or name.startswith("["):  # [unknown], [traditional]...
            skip.add(aid)
        names[aid] = (r[1], name, _text(r[13]))
    _log(t0, f"{len(names):,} artists")

    people: Dict[int, List[int]] = {}
    versus: Set[int] = set()
    for r in _rows(folder, "artist_credit_name", 5):
        credit = int(r[0])
        people.setdefault(credit, []).append(int(r[2]))
        if re.search(r"\bvs\b|\bversus\b", r[4], re.I):
            versus.add(credit)  # usually two separate songs mixed together
    shared = {c: list(dict.fromkeys(p)) for c, p in people.items() if len(p) > 1 and c not in versus}
    shared = {c: p for c, p in shared.items()
              if 2 <= len(p) <= MAX_ARTISTS_ON_SONG and not skip.intersection(p)}
    _log(t0, f"{len(people):,} credits, {len(shared):,} shared")

    # Songs with a shared credit
    credit_of = array("i")  # recording -> credit, for every recording
    songs: Dict[int, Tuple[str, str, int]] = {}
    for r in _rows(folder, "recording", 9):
        rid, credit = int(r[0]), int(r[3])
        if rid >= len(credit_of):
            credit_of.extend([0]) if rid == len(credit_of) else credit_of.frombytes(bytes(4 * (rid + 1 - len(credit_of))))
        credit_of[rid] = credit
        if credit in shared and r[8] != "t" and " / " not in r[2]:  # not a video or a DJ medley
            songs[rid] = (r[1], _text(r[2]), credit)
    _log(t0, f"{len(credit_of):,} recordings, {len(songs):,} shared songs")

    coded = {rid for rid in (int(r[1]) for r in _rows(folder, "isrc", 3)) if rid in songs}
    _log(t0, f"{len(coded):,} of them have an ISRC")

    # Which releases are proper ones
    secondary: Dict[str, Set[str]] = {}
    for r in _rows(folder, "release_group_secondary_type_join", 2):
        secondary.setdefault(r[0], set()).add(r[1])
    groups = {r[0] for r in _rows(folder, "release_group", 5)
              if r[4] in PRIMARY and secondary.get(r[0], set()) <= PROPER_SECONDARY}
    releases = {int(r[0]) for r in _rows(folder, "release", 6) if r[5] == OFFICIAL and r[4] in groups}
    media = {int(r[0]) for r in _rows(folder, "medium", 2) if int(r[1]) in releases}
    _log(t0, f"{len(releases):,} proper releases")

    # Each time a song is on a release is a sign of how well known it and its artists are
    plays = array("i", bytes(4 * (max(people) + 1)))  # credit -> tracks
    tracks: Dict[int, int] = {}
    official: Set[int] = set()
    for r in _rows(folder, "track", 4):
        rid = int(r[2])
        if rid < len(credit_of):
            plays[credit_of[rid]] += 1
        if rid in songs:
            tracks[rid] = tracks.get(rid, 0) + 1
            if int(r[3]) in media:
                official.add(rid)
    known: Dict[int, int] = {}
    for credit, who in people.items():
        if plays[credit]:
            for a in who:
                known[a] = known.get(a, 0) + plays[credit]
    _log(t0, f"{len(official):,} shared songs on proper releases")

    # The plainest, best known song for each pair, and how many they have
    best: Dict[Tuple[int, int], Tuple[tuple, int]] = {}
    count: Dict[Tuple[int, int], int] = {}
    for rid, (gid, title, credit) in songs.items():
        if rid not in coded and rid not in official:
            continue
        who = sorted(shared[credit])
        rank = (len(who), -tracks.get(rid, 0), rid not in coded, len(title), gid)
        for i, a in enumerate(who):
            for b in who[i + 1:]:
                count[(a, b)] = count.get((a, b), 0) + 1
                old = best.get((a, b))
                if old is None or rank < old[0]:
                    best[(a, b)] = (rank, rid)
    _log(t0, f"{len(best):,} pairs")

    used = sorted({a for pair in best for a in pair}, key=lambda a: names[a][0])  # by gid, so ids can be bisected
    index = {a: i for i, a in enumerate(used)}
    song_ids = sorted({rid for _, rid in best.values()})
    song_index = {rid: i for i, rid in enumerate(song_ids)}

    neighbors: List[List[Tuple[int, int, int]]] = [[] for _ in used]
    for (a, b), (_, rid) in best.items():
        i, j, s, n = index[a], index[b], song_index[rid], min(count[(a, b)], 65535)
        neighbors[i].append((j, s, n))
        neighbors[j].append((i, s, n))
    offsets, targets, edge_songs, edge_counts = array("I", [0]), array("I"), array("I"), array("H")
    for mine in neighbors:
        for j, s, n in sorted(mine):
            targets.append(j)
            edge_songs.append(s)
            edge_counts.append(n)
        offsets.append(len(targets))

    spotify: List[Tuple[str, int]] = []
    pages = {}
    for r in _rows(folder, "url", 3):
        m = re.search(r"open\.spotify\.com/artist/([A-Za-z0-9]{22})", r[2])
        if m:
            pages[r[0]] = m[1]
    links = array("I", bytes(4 * len(used)))  # pages elsewhere about each artist
    for r in _rows(folder, "l_artist_url", 4):
        i = index.get(int(r[2]))
        if i is not None:
            links[i] += 1
            if r[3] in pages:
                spotify.append((pages[r[3]], i))
    aliases = sorted({(index[int(r[1])], _text(r[2])) for r in _rows(folder, "artist_alias", 3)
                      if int(r[1]) in index and _text(r[2]) != names[int(r[1])][1]})
    stats = {"artists": len(used), "pairs": len(best), "songs": len(song_ids), "aliases": len(aliases),
             "spotify": len(spotify)}

    # How well known an artist is. Tracks alone favour ambient and classical catalogs; artists people
    # look up have pages about them all over the web, and work with many others.
    fame = array("I", (min(2**32 - 1, round(FAME(links[i], len(neighbors[i]), known.get(a, 0))))
                       for i, a in enumerate(used)))

    # What people might type: names, other names, and each later word ("fike" finds Dominic Fike)
    typed: Set[Tuple[str, int, int]] = set()
    for i, name, own in [(i, names[a][1], 1) for a, i in index.items()] + [(i, name, 0) for i, name in aliases]:
        words = name.split()
        whole = plain(name)
        typed.add((whole, i, 2 + own))
        for k in range(1, min(len(words), 6)):
            rest = plain(" ".join(words[k:]))
            if len(rest) > 1 and rest != whole:
                typed.add((rest, i, own))
    keys = sorted(typed, key=lambda t: (t[0].encode(), t[1], t[2]))

    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        def text(name: str, items: List[str]) -> None:
            """Strings end to end, and where each one starts."""
            blob, starts = bytearray(), array("I", [0])
            for item in items:
                blob += item.encode()
                starts.append(len(blob))
            z.writestr(name, bytes(blob))
            z.writestr(name + ".at", starts.tobytes())

        gids = lambda items: b"".join(bytes.fromhex(g.replace("-", "")) for g in items)
        exported = (folder / "TIMESTAMP").read_text().strip() if (folder / "TIMESTAMP").exists() else ""
        z.writestr("about.json", json.dumps({"format": FORMAT, "exported": exported, **stats}))
        z.writestr("artist_ids", gids(names[a][0] for a in used))
        text("artist_names", [names[a][1] for a in used])
        text("artist_notes", [names[a][2] for a in used])
        z.writestr("artist_known", fame.tobytes())
        z.writestr("song_ids", gids(songs[r][0] for r in song_ids))
        text("song_names", [songs[r][1] for r in song_ids])
        z.writestr("offsets", offsets.tobytes())
        z.writestr("targets", targets.tobytes())
        z.writestr("edge_songs", edge_songs.tobytes())
        z.writestr("edge_counts", edge_counts.tobytes())
        text("search_keys", [k for k, _, _ in keys])
        z.writestr("search_artists", array("I", [i for _, i, _ in keys]).tobytes())
        z.writestr("search_kinds", bytes(w for _, _, w in keys))
        z.writestr("spotify", "\n".join(f"{sid} {i}" for sid, i in sorted(spotify)))
    _compare_fame(used, names, aliases, best, index, links, neighbors, known)
    _log(t0, f"wrote {out.stat().st_size / 1e6:.1f} MB: {stats}")
    return stats


def _compare_fame(used, names, aliases, best, index, links, neighbors, known):  # temporary
    from . import answer_key
    pairs = [p for p in answer_key.load() if p.songs == 1]
    want = {plain(n) for p in pairs for n in p[:2]}
    own, other = {}, {}
    for i, a in enumerate(used):
        if plain(names[a][1]) in want:
            own.setdefault(plain(names[a][1]), set()).add(i)
    for i, n in aliases:
        if plain(n) in want:
            other.setdefault(plain(n), set()).add(i)
    f = {"tracks": lambda l, g, t: t, "links": lambda l, g, t: l, "people": lambda l, g, t: g,
         "l*g^.5": lambda l, g, t: (1 + l) * (1 + g) ** .5, "FAME": FAME, "l*g": lambda l, g, t: (1 + l) * (1 + g)}
    score = lambda fn, i: fn(links[i], len(neighbors[i]), known.get(used[i], 0))
    adj = [set(x[0] for x in n) for n in neighbors]
    for name, fn in f.items():
        for cut in (1, 4, 20, 1e9):
            def pick(n):
                c = {i: score(fn, i) / cut for i in other.get(plain(n), ())}
                c.update({i: score(fn, i) for i in own.get(plain(n), ())})
                return max(c, key=c.get) if c else None
            miss = [p for p in pairs if pick(p.target) not in adj[pick(p.source) or 0]]
            print(f"{name:8} alias/{cut}: {len(pairs) - len(miss)}/{len(pairs)}", [f"{p.source}+{p.target}" for p in miss])
    for n in sorted(want):
        c = sorted(own.get(n, set()) | other.get(n, set()), key=lambda i: -score(FAME, i))[:4]
        if len(c) > 1:
            print(n, [(names[used[i]][1], names[used[i]][2][:25], links[i], len(neighbors[i]), known.get(used[i], 0)) for i in c])


MUST_CONNECT = [("Jordan Ward", "Jorjiana", 4), ("Kendrick Lamar", "Drake", 1), ("Jorjiana", "Remi Wolf", 2)]
MOST_MEMORY_MB = 450  # what the site can spare


def check(path: Path, floor: float = 0.95) -> bool:
    """Whether a built file is fit to publish: right answers, fast, and small enough. No network."""
    import random
    import resource

    from . import answer_key
    from .world import World

    memory = lambda: resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (1 if sys.platform == "linux" else 1024) / 1024
    before, t0 = memory(), time.time()
    w = World.from_file(path)
    print(f"loaded in {time.time() - t0:.1f}s, {memory() - before:.0f} MB: {w.about}")
    ok = memory() < MOST_MEMORY_MB

    def who(name: str) -> int:
        found = w.find_exact(name) or w.find(name, 1)
        if not found:
            raise RuntimeError(f"{name} isn't here")
        return found[0]

    def ask(pair: Any) -> Dict[str, Any]:
        found = w.routes(who(pair.source), who(pair.target))
        return {"steps": len(found.levels) if found else 0, "coverage": {"checked": True, "state": "checked"}}

    result = answer_key.score(answer_key.load(), ask, log=lambda _: None)
    print(answer_key.report(result))
    ok = ok and result["right"] >= floor * result["total"]

    for a, b, at_most in MUST_CONNECT:
        found = w.routes(who(a), who(b))
        drawn = w.draw(found) if found else {"steps": 0, "path": [], "route_count": 0}
        ok = ok and 0 < drawn["steps"] <= at_most
        print(f"{a} to {b}: {drawn['steps']} of at most {at_most}, {drawn['route_count']} ways:",
              " > ".join(f"{s['via_track_name']} > {s['next_artist_name']}" for s in drawn["path"]))

    famous = sorted(range(len(w)), key=w.known, reverse=True)[:5000]
    for group, people in (("well-known", famous), ("any", range(len(w)))):
        rng, took, steps = random.Random(1), [], []
        for _ in range(500):
            a, b = rng.sample(people, 2)
            t = time.perf_counter()
            found = w.routes(a, b)
            if found:
                w.draw(found)
            took.append((time.perf_counter() - t) * 1000)
            steps.append(len(found.levels) if found else 0)
        took.sort()
        print(f"500 pairs of {group} artists: middle {took[250]:.1f} ms, slowest {took[-1]:.0f} ms, "
              f"{sum(map(bool, steps))} connected, longest {max(steps)} songs")
    t = time.perf_counter()
    for text in ("d", "dr", "drake", "sm", "clair", "miley cyrus", "jt", "dave", "jordan w", "the", "raven lenae"):
        t = time.perf_counter()
        names = [w.name(i) for i in w.find(text, 6)]
        print(f"typing {text!r}: {(time.perf_counter() - t) * 1000:.0f} ms, {names}")
    print(f"peak memory {memory():.0f} MB")
    return ok


def main(argv: List[str]) -> int:
    if len(argv) == 3 and argv[0] == "build":
        build(Path(argv[1]), Path(argv[2]))
        return 0
    if len(argv) == 2 and argv[0] == "check":
        return 0 if check(Path(argv[1])) else 1
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
