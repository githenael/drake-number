import argparse
import os
from typing import NoReturn

from dotenv import load_dotenv

from .spotify_client import search_artist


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


