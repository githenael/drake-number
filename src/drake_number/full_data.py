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
from typing import Dict, Iterator, List, Set, Tuple

from .musicbrainz import MAX_ARTISTS_ON_SONG, VARIOUS_ARTISTS

FORMAT = 1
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
    for r in _rows(folder, "l_artist_url", 4):
        if r[3] in pages and int(r[2]) in index:
            spotify.append((pages[r[3]], index[int(r[2])]))
    aliases = sorted({(index[int(r[1])], _text(r[2])) for r in _rows(folder, "artist_alias", 3)
                      if int(r[1]) in index and _text(r[2]) != names[int(r[1])][1]})
    stats = {"artists": len(used), "pairs": len(best), "songs": len(song_ids), "aliases": len(aliases),
             "spotify": len(spotify)}

    line = lambda items: "\n".join(x.replace("\n", " ") for x in items)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        stamp = (folder / "TIMESTAMP").read_text().strip() if (folder / "TIMESTAMP").exists() else ""
        z.writestr("about.json", json.dumps({"format": FORMAT, "exported": stamp, **stats}))
        z.writestr("artist_ids", b"".join(bytes.fromhex(names[a][0].replace("-", "")) for a in used))
        z.writestr("artist_names", line(names[a][1] for a in used))
        z.writestr("artist_notes", line(names[a][2] for a in used))
        z.writestr("artist_known", array("I", [known.get(a, 0) for a in used]).tobytes())
        z.writestr("song_ids", b"".join(bytes.fromhex(songs[r][0].replace("-", "")) for r in song_ids))
        z.writestr("song_names", line(songs[r][1] for r in song_ids))
        z.writestr("offsets", offsets.tobytes())
        z.writestr("targets", targets.tobytes())
        z.writestr("edge_songs", edge_songs.tobytes())
        z.writestr("edge_counts", edge_counts.tobytes())
        z.writestr("aliases", line(f"{i}\t{name}" for i, name in aliases))
        z.writestr("spotify", line(f"{sid}\t{i}" for sid, i in sorted(spotify)))
    _log(t0, f"wrote {out.stat().st_size / 1e6:.1f} MB: {stats}")
    return stats


def main(argv: List[str]) -> int:
    if len(argv) != 3 or argv[0] != "build":
        print(__doc__)
        return 2
    build(Path(argv[1]), Path(argv[2]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
