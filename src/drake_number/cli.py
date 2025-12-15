import argparse
import os
from typing import NoReturn

from dotenv import load_dotenv

from .spotify_client import (
    get_artist_track_ids,
    get_track,
    get_tracks,
    search_artist,
)


def _load_env() -> None:
    """
    Load environment variables from a .env file, if present.

    This should be called before any Spotify API calls so that
    SPOTIFY_CLIENT_ID and SPOTIFY_CLIENT_SECRET are available.
    """
    # Only load once; dotenv is idempotent but we can avoid extra work.
    load_dotenv()


def _cmd_search(args: argparse.Namespace) -> NoReturn:
    _load_env()
    artists = search_artist(args.name, limit=args.limit)

    if not artists:
        print("No artists found.")
        raise SystemExit(0)

    for idx, artist in enumerate(artists, start=1):
        name = artist.get("name")
        popularity = artist.get("popularity")
        artist_id = artist.get("id")
        print(f"{idx}. {name} (popularity: {popularity}, id: {artist_id})")

    raise SystemExit(0)


def _cmd_tracks(args: argparse.Namespace) -> NoReturn:
    _load_env()

    artists = search_artist(args.name, limit=1)
    if not artists:
        print(f"No artist found matching {args.name!r}.")
        raise SystemExit(1)

    artist = artists[0]
    artist_name = artist.get("name")
    artist_id = artist.get("id")

    if not artist_id:
        print("Resolved artist has no id; cannot fetch tracks.")
        raise SystemExit(1)

    track_ids = get_artist_track_ids(artist_id, max_tracks=args.max_tracks)
    count = len(track_ids)

    print(f"Artist: {artist_name} (id: {artist_id})")
    print(f"Total collected track IDs: {count}")

    if not track_ids:
        raise SystemExit(0)

    # Fetch a few sample tracks to display titles
    sample_size = min(5, count)
    sample_ids = track_ids[:sample_size]
    tracks = get_tracks(sample_ids)

    print("Sample tracks:")
    for idx, track in enumerate(tracks, start=1):
        name = track.get("name")
        tid = track.get("id")
        print(f"  {idx}. {name} (id: {tid})")

    raise SystemExit(0)


def _cmd_neighbors(args: argparse.Namespace) -> NoReturn:
    """
    Build a small undirected artist-artist graph from shared tracks and
    print a few neighbors of the given artist as a sanity check.
    """
    _load_env()

    artists = search_artist(args.name, limit=1)
    if not artists:
        print(f"No artist found matching {args.name!r}.")
        raise SystemExit(1)

    artist = artists[0]
    artist_name = artist.get("name")
    artist_id = artist.get("id")

    if not artist_id:
        print("Resolved artist has no id; cannot build neighbors.")
        raise SystemExit(1)

    track_ids = get_artist_track_ids(artist_id, max_tracks=args.max_tracks)
    if not track_ids:
        print(f"No tracks found for artist {artist_name!r}.")
        raise SystemExit(0)

    # Build adjacency map: adj[artist_id][neighbor_id] = {track_id, track_name}
    adj: dict[str, dict[str, dict[str, str]]] = {}
    artist_names: dict[str, str] = {}

    for tid in track_ids:
        info = get_track(tid)
        track_id = info.get("track_id")
        track_name = info.get("track_name")
        artists_on_track = info.get("artists", []) or []

        ids: list[str] = []
        for a in artists_on_track:
            if not isinstance(a, dict):
                continue
            aid = a.get("id")
            aname = a.get("name")
            if not aid:
                continue
            artist_names[aid] = aname or aid
            ids.append(aid)

        # Connect every pair of artists on this track
        for i in range(len(ids)):
            for j in range(i + 1, len(ids)):
                a_id = ids[i]
                b_id = ids[j]
                if a_id == b_id:
                    continue

                edge_payload = {
                    "track_id": track_id,
                    "track_name": track_name,
                }
                adj.setdefault(a_id, {})[b_id] = edge_payload
                adj.setdefault(b_id, {})[a_id] = edge_payload

    neighbors = adj.get(artist_id, {})

    print(f"Artist: {artist_name} (id: {artist_id})")
    print(f"Total neighbors found: {len(neighbors)}")

    if not neighbors:
        raise SystemExit(0)

    print("Sample neighbors:")
    for idx, (neighbor_id, edge) in enumerate(
        list(neighbors.items())[:10],
        start=1,
    ):
        neighbor_name = artist_names.get(neighbor_id, neighbor_id)
        track_name = edge.get("track_name")
        track_id = edge.get("track_id")
        print(
            f"  {idx}. {neighbor_name} (id: {neighbor_id}) "
            f"via '{track_name}' ({track_id})"
        )

    raise SystemExit(0)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="drake-number Spotify utilities",
    )

    subparsers = parser.add_subparsers(dest="command", required=True)

    search = subparsers.add_parser(
        "search",
        help="Search Spotify for artists by name.",
    )
    search.add_argument("name", help="Artist name to search for.")
    search.add_argument(
        "--limit",
        type=int,
        default=5,
        help="Maximum number of artists to return (default: 5).",
    )
    search.set_defaults(func=_cmd_search)

    tracks = subparsers.add_parser(
        "tracks",
        help="Fetch a bounded set of track IDs for an artist and show samples.",
    )
    tracks.add_argument("name", help="Artist name to fetch tracks for.")
    tracks.add_argument(
        "--max-tracks",
        type=int,
        default=100,
        help="Maximum number of track IDs to collect (default: 100).",
    )
    tracks.set_defaults(func=_cmd_tracks)

    neighbors = subparsers.add_parser(
        "neighbors",
        help="Show neighboring artists for a given artist based on shared tracks.",
    )
    neighbors.add_argument("name", help="Artist name to inspect.")
    neighbors.add_argument(
        "--max-tracks",
        type=int,
        default=100,
        help="Maximum number of tracks to use when building the graph (default: 100).",
    )
    neighbors.set_defaults(func=_cmd_neighbors)

    return parser


def main() -> NoReturn:
    parser = build_parser()
    args = parser.parse_args()

    if hasattr(args, "func"):
        args.func(args)
    else:
        parser.print_help()
        raise SystemExit(1)


if __name__ == "__main__":
    main()


