"""Score the site against songs we know exist.

    python -m drake_number.answer_key                    # read MusicBrainz ourselves
    python -m drake_number.answer_key --url https://...  # ask a running site

Uses MusicBrainz and saved songs only, never Spotify. Exits 1 if the score is
under --floor, and lists every miss.
"""
from __future__ import annotations

import argparse
import hashlib
import sys
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, NamedTuple, Optional

KEY_FILE = Path(__file__).parent / "data" / "answer_key.txt"
PAIRS = 200


class Pair(NamedTuple):
    source: str
    target: str
    songs: int  # the most songs apart they can be
    why: str


def direct_pairs(path: Path = KEY_FILE) -> List[Pair]:
    pairs = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.startswith("#"):
            a, b, song = (part.strip() for part in line.split("|"))
            pairs.append(Pair(a, b, 1, song))
    return pairs


def load(path: Path = KEY_FILE, total: int = PAIRS) -> List[Pair]:
    """Every pair one song apart, topped up to ``total`` with pairs two apart.

    The first song in the file is the first reported mistake's, so its two-song
    pairs always come first. The rest are picked by hash: spread out, and the
    same every time.
    """
    direct = direct_pairs(path)
    joined = {frozenset(p[:2]) for p in direct}
    links: Dict[str, List[tuple]] = {}
    for p in direct:
        links.setdefault(p.source, []).append((p.target, p.why))
        links.setdefault(p.target, []).append((p.source, p.why))
    two: Dict[frozenset, Pair] = {}
    for middle, ends in links.items():
        for i, (a, song_a) in enumerate(ends):
            for b, song_b in ends[i + 1:]:
                if a != b and frozenset((a, b)) not in joined:
                    two.setdefault(frozenset((a, b)), Pair(a, b, 2, f"{song_a}, {middle}, {song_b}"))
    first = {direct[0].source, direct[1].source}
    ranked = sorted(two.values(), key=lambda p: (set(p[:2]) != first, hashlib.md5("|".join(p[:2]).encode()).hexdigest()))
    # Two-song pairs go first: checking a direct pair saves a song that would make them easier.
    return ranked[: max(0, total - len(direct))] + direct


# Pairs the site once got wrong, scored every time.
PINNED = (frozenset(("Jorjiana", "Remi Wolf")), frozenset(("Dominic Fike", "BTS")))


def sample(pairs: List[Pair], size: int, day: int) -> List[Pair]:
    """A different ``size`` pairs each day, in turn: the pinned ones, then half two songs apart and half one."""
    pinned = [p for p in pairs if frozenset(p[:2]) in PINNED]
    picked = list(pinned)
    for songs, count in ((2, size // 2 - len(pinned)), (1, size - size // 2)):
        rest = [p for p in pairs if p.songs == songs and p not in pinned]
        start = day * count % len(rest)
        picked += (rest + rest)[start:start + min(count, len(rest))]
    return picked


def score(pairs: List[Pair], answer: Callable[[Pair], Dict[str, Any]], log=print) -> Dict[str, Any]:
    """Ask for every pair. ``answer`` returns {"steps", "coverage"} or raises."""
    right, misses, false_checks = 0, [], []
    for i, pair in enumerate(pairs, 1):
        try:
            got = answer(pair)
            steps, checked = got.get("steps") or 0, (got.get("coverage") or {}).get("checked", False)
            note = f"got {steps or 'no route'}"
        except Exception as exc:
            steps, checked, note = 0, False, f"error: {exc}"
        if 0 < steps <= pair.songs:
            right += 1
        else:
            states = "" if note.startswith("error") else (got.get("coverage") or {}).get("state", "")
            line = f"{pair.source} to {pair.target}: should be {pair.songs}, {note} ({pair.why}){' [' + states + ']' if states else ''}"
            misses.append(line)
            if checked:
                false_checks.append(line)
            log(f"{i:4} MISS {line}")
        if i % 20 == 0:
            log(f"{i:4} of {len(pairs)}: {right} right")
    return {"right": right, "total": len(pairs), "misses": misses, "false_checks": false_checks}


def report(result: Dict[str, Any]) -> str:
    share = result["right"] / max(1, result["total"])
    lines = [f"## Accuracy: {share:.1%} ({result['right']} of {result['total']} pairs)", "",
             f"Wrong answers marked \"checked\": {len(result['false_checks'])}", ""]
    lines += [f"- {m}" for m in result["misses"]]
    return "\n".join(lines) + "\n"


def ask_site(url: str) -> Callable[[Pair], Dict[str, Any]]:
    import requests

    def ask(pair: Pair) -> Dict[str, Any]:
        for _ in range(6):
            time.sleep(2.1)  # the endpoint allows 30 a minute
            reply = requests.post(f"{url}/api/check", json={"source": pair.source, "target": pair.target}, timeout=180)
            if reply.status_code != 429:
                break
            time.sleep(30)
        if reply.status_code != 200:
            raise RuntimeError(f"HTTP {reply.status_code} {reply.text[:120]}")
        return reply.json()

    return ask


def ask_here() -> Callable[[Pair], Dict[str, Any]]:
    """The same steps as the site's /api/check, without a server."""
    from . import checked, musicbrainz
    from .graph import ArtistGraph

    checked.start()
    reader = checked.reader()

    def ask(pair: Pair) -> Dict[str, Any]:
        ids = [reader.find_by_name(name, 120) for name in pair[:2]]
        if not all(ids):
            raise RuntimeError(f"not on MusicBrainz: {[n for n, i in zip(pair[:2], ids) if not i]}")
        check = reader.check(*ids)
        if check:
            check.done.wait(300)
        graph = ArtistGraph.from_neighbor_maps(musicbrainz.add_to({}, checked.current()))
        source, target = (next((g for g in checked.graph_ids(i) if g in graph), i) for i in ids)
        steps = graph.bfs_from(target).distance(source) if target in graph else None
        return {"steps": steps, "coverage": reader.coverage(
            {"id": ids[0], "name": pair.source}, {"id": ids[1], "name": pair.target}, steps or 0)}

    return ask


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--url", help="a running API to ask instead of reading MusicBrainz here")
    parser.add_argument("--floor", type=float, default=0.0, help="fail under this share right, 0 to 1")
    parser.add_argument("--pairs", type=int, default=PAIRS)
    parser.add_argument("--sample", type=int, help="only this many pairs, different ones each day")
    parser.add_argument("--report", type=Path, help="also write the result here as Markdown")
    args = parser.parse_args(argv)
    pairs = load(total=args.pairs)
    if args.sample and args.sample < len(pairs):
        pairs = sample(pairs, args.sample, int(time.time() // 86400))
    result = score(pairs, ask_site(args.url.rstrip("/")) if args.url else ask_here(),
                   log=lambda line: print(line, flush=True))
    text = report(result)
    print("\n" + text)
    if args.report:
        args.report.write_text(text, encoding="utf-8")
    return 0 if result["right"] >= args.floor * result["total"] else 1


if __name__ == "__main__":
    sys.exit(main())
