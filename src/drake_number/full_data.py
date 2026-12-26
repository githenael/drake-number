"""Every collaboration in MusicBrainz, built from its full database export.

    python -m drake_number.full_data build <folder with the extracted tables> <output file>

The export is about 7 GB, so ``.github/workflows/full-data.yml`` downloads it
and publishes the result, which is small enough to hold in memory. Core
MusicBrainz data is CC0. Genres and tags aren't used: they're published under a
non-commercial licence.

What counts as a collaboration is the same as everywhere else in the app: 2 to
10 people credited on a song that came out properly (it has an ISRC, or is on an
official album, single or EP). See ``musicbrainz.credited_artists``. Mashups are
left out: they credit artists who never met.
"""
from __future__ import annotations

import json
import re
import sys
import time
import unicodedata
import zipfile
from array import array
from pathlib import Path
from typing import Any, Dict, Iterator, List, NamedTuple, Set, Tuple

from .musicbrainz import MAX_ARTISTS_ON_SONG, TWO_SONGS, VARIOUS_ARTISTS, plain

FORMAT = 1
FAME = lambda links, people: 10 * (1 + links) ** 2 * (1 + people) ** 0.25
STRENGTH_UNIT = 100  # a song by just the two of them
NOT_TOGETHER = Path(__file__).parent / "data" / "not_together.txt"
REMIX = re.compile(r"\(([^()]*?)\s(?:re-?mix|rmx|edit|bootleg|mix|dub|rework|flip|version)\b[^()]*\)", re.I)
OFFICIAL = "1"
PRIMARY = {"1", "2", "3"}  # album, single, EP
PROPER_SECONDARY = {"2", "9"}  # soundtrack, mixtape/street. Remix releases without label codes are mostly fan edits.
_ESCAPES = {"t": "\t", "n": " ", "r": " ", "\\": "\\", "b": "", "f": "", "v": " "}


def _text(raw: str) -> str:
    """Undo PostgreSQL's COPY escaping."""
    return raw if "\\" not in raw else re.sub(r"\\(.)", lambda m: _ESCAPES.get(m[1], m[1]), raw)


def _rows(folder: Path, table: str, columns: int) -> Iterator[List[str]]:
    """Rows of a table, split into the first ``columns`` columns and the rest."""
    with open(folder / table, encoding="utf-8", newline="\n") as f:
        for line in f:
            yield line.rstrip("\n").split("\t", columns)


def _not_together() -> Dict[str, List[Set[str]]]:
    """Known wrong links: {song title: [the two artists]}."""
    out: Dict[str, List[Set[str]]] = {}
    for line in NOT_TOGETHER.read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.startswith("#"):
            a, b, title = (plain(part) for part in line.split(" | "))
            out.setdefault(title, []).append({a, b})
    return out


class Roles(NamedTuple):
    """What MusicBrainz says about how songs were made, beyond who is credited."""

    mashups: Set[int]  # recordings mixed together from others
    samples: Dict[int, Set[int]]  # recording -> recordings it samples
    performers: Dict[int, Set[int]]  # recording -> artists who sing or play on it
    guests_on_tape: Dict[int, Set[int]]  # recording -> artists who are only sampled on it, or only remixed it


def _roles(folder: Path) -> Roles:
    kinds = {r[0]: (r[4], r[5], r[6].lower()) for r in _rows(folder, "link_type", 8)}
    links = {r[0]: kinds[r[1]] for r in _rows(folder, "link", 2) if r[1] in kinds
             and kinds[r[1]][:2] in (("recording", "recording"), ("artist", "recording"))}
    roles = Roles(set(), {}, {}, {})
    for r in _rows(folder, "l_recording_recording", 4):  # r[2] is made from r[3]
        name = links.get(r[1], ("", "", ""))[2]
        if "mash" in name:
            roles.mashups.add(int(r[2]))
        elif "sample" in name:
            roles.samples.setdefault(int(r[2]), set()).add(int(r[3]))
    for r in _rows(folder, "l_artist_recording", 4):  # artist r[2] on recording r[3]
        name = links.get(r[1], ("", "", ""))[2]
        if name in ("vocal", "instrument", "performer"):
            roles.performers.setdefault(int(r[3]), set()).add(int(r[2]))
        elif "sample" in name or name == "remixer":
            roles.guests_on_tape.setdefault(int(r[3]), set()).add(int(r[2]))
    return roles


def _latin(name: str) -> bool:
    letters = [c for c in name if c.isalpha()]
    return not letters or any("LATIN" in unicodedata.name(c, "") for c in letters)


def _log(started: float, message: str) -> None:
    print(f"{time.monotonic() - started:6.0f}s  {message}", flush=True)


def build(folder: Path, out: Path) -> Dict[str, int]:
    t0 = time.monotonic()

    # Who is on each credit
    names: Dict[int, Tuple[str, str, str]] = {}  # artist -> (gid, name, note)
    years: Dict[int, Tuple[int, int, bool]] = {}  # artist -> (born or formed, died, is a person)
    skip: Set[int] = set()
    for r in _rows(folder, "artist", 14):
        aid = int(r[0])
        name = _text(r[2])
        if r[1] == VARIOUS_ARTISTS or name.startswith("["):  # [unknown], [traditional]...
            skip.add(aid)
        names[aid] = (r[1], name, _text(r[13]))
        if r[4] != "\\N" or r[7] != "\\N":
            years[aid] = (int(r[4]) if r[4] != "\\N" else -9999, int(r[7]) if r[7] != "\\N" else 9999, r[10] == "1")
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

    roles = _roles(folder)
    sampled = {source for sources in roles.samples.values() for source in sources}
    _log(t0, f"{len(roles.mashups):,} recordings listed as mashups, {len(roles.samples):,} with samples, "
             f"{len(roles.performers):,} with performers")
    credit_of_sample: Dict[int, int] = {}

    # Songs with a shared credit
    recordings = 0
    songs: Dict[int, Tuple[str, str, int]] = {}
    for r in _rows(folder, "recording", 9):
        rid, credit = int(r[0]), int(r[3])
        recordings += 1
        # Not a video, a DJ medley, or "Skyfall X Mask Off"
        if credit in shared and r[8] != "t" and " / " not in r[2] and not TWO_SONGS.search(r[2]) \
                and rid not in roles.mashups:
            songs[rid] = (r[1], _text(r[2]), credit)
        if rid in sampled:
            credit_of_sample[rid] = credit
    _log(t0, f"{recordings:,} recordings, {len(songs):,} shared songs")

    wrong = _not_together()
    for rid, (_, title, credit) in list(songs.items()):
        if plain(title) in wrong:
            who = {plain(names[a][1]) for a in shared[credit]}
            if any(pair <= who for pair in wrong[plain(title)]):
                del songs[rid]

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

    # Each time a song is on a release is a sign of how well known it is
    tracks: Dict[int, int] = {}
    official: Set[int] = set()
    for r in _rows(folder, "track", 4):
        rid = int(r[2])
        if rid in songs:
            tracks[rid] = tracks.get(rid, 0) + 1
            if int(r[3]) in media:
                official.add(rid)
    _log(t0, f"{len(official):,} shared songs on proper releases")

    def absent(rid: int) -> Dict[int, str]:
        """Credited artists who weren't there when a song was made, and why."""
        _, title, credit = songs[rid]
        who = shared[credit]
        there = roles.performers.get(rid, set())
        used = {a for source in roles.samples.get(rid, ()) for a in people.get(credit_of_sample.get(source, -1), ())}
        out: Dict[int, str] = {}
        remix = REMIX.search(title)
        for a in who:
            if a in there:
                continue
            if a in roles.guests_on_tape.get(rid, ()):
                out[a] = "sampled or remixer"
            elif a in used and a != who[0]:  # the first artist can sample themselves
                out[a] = "sampled"
            elif remix and len(plain(names[a][1])) > 2 and plain(names[a][1]) in plain(remix[1]):
                out[a] = "remixer in title"
        return out

    def never_met(a: int, b: int) -> bool:
        """One had died before the other was twelve, or before the group formed."""
        for x, y in ((a, b), (b, a)):
            died, (born, _, person) = years.get(x, (0, 9999, True)), years.get(y, (-9999, 0, True))
            if died[2] and died[1] < born + (12 if person else 0):
                return True
        return False

    # The plainest, best known song for each pair, and how closely they've worked together
    best: Dict[Tuple[int, int], Tuple[tuple, int]] = {}
    # A song by two people says more about them than one of six, where some may only be credited
    # because the whole album is (Young Thug on every track of "Slime Language 3").
    strength: Dict[Tuple[int, int], float] = {}
    dropped: Dict[Tuple[int, int], Tuple[str, int]] = {}
    for rid, (gid, title, credit) in songs.items():
        if rid not in coded and rid not in official:
            continue
        gone = absent(rid)
        who = sorted(shared[credit])
        rank = (len(who), -tracks.get(rid, 0), rid not in coded, len(title), gid)
        for i, a in enumerate(who):
            for b in who[i + 1:]:
                why = gone.get(a) or gone.get(b) or ("never met" if never_met(a, b) else "")
                if why:
                    dropped.setdefault((a, b), (why, rid))
                    continue
                strength[(a, b)] = strength.get((a, b), 0) + 1 / (len(who) - 1)
                old = best.get((a, b))
                if old is None or rank < old[0]:
                    best[(a, b)] = (rank, rid)
    _log(t0, f"{len(best):,} pairs")
    _explain(best, dropped, songs, shared, names, roles, years, coded, official)

    used = sorted({a for pair in best for a in pair}, key=lambda a: names[a][0])  # by gid, so ids can be bisected
    index = {a: i for i, a in enumerate(used)}
    song_ids = sorted({rid for _, rid in best.values()})
    song_index = {rid: i for i, rid in enumerate(song_ids)}

    neighbors: List[List[Tuple[int, int, int]]] = [[] for _ in used]
    for (a, b), (_, rid) in best.items():
        i, j, s, n = index[a], index[b], song_index[rid], min(round(STRENGTH_UNIT * strength[(a, b)]), 65535)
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
    renamed: List[Tuple[int, str]] = []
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
    # Show ሙላቱ አስታጥቄ as "Mulatu Astatke", the name English speakers look for. The original still finds him.
    for r in _rows(folder, "artist_alias", 15):
        a = int(r[1])
        if a in index and r[3].startswith("en") and r[14] == "t" and not _latin(names[a][1]) and _latin(_text(r[2])):
            gid, original, note = names[a]
            names[a] = (gid, _text(r[2]), f"{original}, {note}" if note else original)
            renamed.append((index[a], original))
    aliases = sorted({(index[int(r[1])], _text(r[2])) for r in _rows(folder, "artist_alias", 3)
                      if int(r[1]) in index and _text(r[2]) != names[int(r[1])][1]} | set(renamed))
    stats = {"artists": len(used), "pairs": len(best), "songs": len(song_ids), "aliases": len(aliases),
             "spotify": len(spotify)}

    # How well known an artist is. Pages about them across the web are the best sign we have: this
    # picks the right person for every name in the answer key, where counting tracks got 8 of 120 songs wrong.
    fame = array("I", (min(2**32 - 1, round(FAME(links[i], len(neighbors[i]))))
                       for i in range(len(used))))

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
        spotify.sort()
        z.writestr("spotify_ids", "".join(sid for sid, _ in spotify))
        z.writestr("spotify_artists", array("I", [i for _, i in spotify]).tobytes())
    _log(t0, f"wrote {out.stat().st_size / 1e6:.1f} MB: {stats}")
    return stats


def _explain(best, dropped, songs, shared, names, roles, years, coded, official):  # temporary
    from collections import Counter
    deg = Counter(a for p in best for a in p)
    famous = {a for a, _ in deg.most_common(4000)}
    gone = {p: v for p, v in dropped.items() if p not in best}
    print("pairs lost", Counter(v[0] for v in gone.values()))
    for why in ("sampled", "sampled or remixer", "remixer in title", "never met"):
        some = [(p, v[1]) for p, v in gone.items() if v[0] == why and (set(p) & famous if why == "sampled" else set(p) <= famous)]
        print(f"\n== {why}: {len(some)}")
        for p, r in some[::max(1, len(some) // 45)]:
            print("  ", " + ".join(f"{names[a][1]} {years.get(a, ('', '', ''))[:2]}" for a in p), "|", songs[r][1], "|", [names[a][1] for a in shared[songs[r][2]]])
    # Credited, but not among the performers MusicBrainz names, though it names other credited artists
    quiet, total = [], 0
    for rid in songs:
        if rid in coded or rid in official:
            who, there = shared[songs[rid][2]], roles.performers.get(rid, set())
            if len(there & set(who)) >= 1:
                total += 1
                if set(who) - there and set(who) <= famous:
                    quiet.append(rid)
    print(f"\n== songs with a named performer {total}; with someone missing {len(quiet)}")
    for r in quiet[::max(1, len(quiet) // 30)]:
        who = shared[songs[r][2]]
        print("  ", songs[r][1], "| credited", [names[a][1] for a in who], "| performs", [names[a][1] for a in who if a in roles.performers[r]])
    for title in ("Biggest Since Michael Jack", "Reminded", "Avatar", "All Night Parking (interlude)", "Proper Education", "Mcks ws, Mcks wr", "Chapter 4 (Blame Game)", "Drifting Out", "Dream Girl", "Turn on the Lights again..", "February 2017", "Get It Together", "Made Up"):
        for r in [r for r, x in songs.items() if x[1] == title][:6]:
            who = shared[songs[r][2]]
            print(title, "|", [names[a][1] for a in who], "| performs", [names[a][1] for a in roles.performers.get(r, ())][:8], "| tape", [names[a][1] for a in roles.guests_on_tape.get(r, ())], "| samples", len(roles.samples.get(r, ())), "| kept", [f"{names[a][1]}+{names[b][1]}" for i, a in enumerate(sorted(who)) for b in sorted(who)[i+1:] if (a, b) in best])


MUST_CONNECT = [("Jordan Ward", "Jorjiana", 4), ("Kendrick Lamar", "Drake", 1), ("Jorjiana", "Remi Wolf", 2),
                ("raven lenae", "Drake", 3), ("Miley Cyrus", "Drake", 3), ("Black Coffee", "Drake", 2), ("Yo-Yo Ma", "Drake", 6),
                ("Taylor Swift", "Drake", 2), ("Radiohead", "Drake", 6), ("Adele", "Drake", 4), ("Aphex Twin", "Drake", 6),
                ("The Beatles", "Drake", 5), ("Pink Floyd", "Drake", 6), ("Fred again..", "Drake", 3),
                ("Uncle Waffles", "Drake", 4), ("Mulatu Astatke", "Drake", 6), ("Clairo", "Drake", 4)]
MUST_NOT_SHARE_A_SONG = [("Radiohead", "JAY-Z"), ("Adele", "Future"), ("Aphex Twin", "Ye"), ("2Pac", "Pink Floyd")]  # mashups
MOST_MEMORY_MB = 350  # what the site can spare


def check(path: Path, floor: float = 0.95) -> bool:
    """Whether a built file is fit to publish: right answers, fast, and small enough. No network."""
    import random
    import resource

    from . import answer_key
    from .world import World

    def memory() -> float:
        """The most used so far, in MB."""
        return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (1024 if sys.platform == "linux" else 1024 ** 2)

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

    for a, b in MUST_NOT_SHARE_A_SONG:
        song = w.edge(who(a), who(b))
        if song:
            ok = False
            print(f"{a} and {b} never made a song together, but there's {song.song}")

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
