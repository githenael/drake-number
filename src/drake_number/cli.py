import argparse
import json
import os
import time
from typing import Any, Callable, Dict, List, NoReturn, Optional

from dotenv import load_dotenv

from . import cache
from .bfs import shortest_path
from .spotify_client import (
    get_artist_neighbors,
    get_artist_track_ids,
    track_list_key,
    get_stats,
    get_tracks,
    get_tracks_batch,
    reset_stats,
    search_artist,
    set_client_credentials,
    set_debug_http,
    set_request_delay,
    SpotifyFetchFailed,
    SpotifyRateLimited,
)


def _normalize_include_groups(include_groups: str) -> str:
    """
    Normalize include_groups string by splitting, stripping whitespace, sorting, and joining.
    
    This ensures equivalent strings like "album, single" and "single,album" produce
    the same normalized result for consistent caching and comparison.
    
    Args:
        include_groups: Comma-separated string of album types
        
    Returns:
        Normalized comma-separated string (sorted, no extra whitespace)
    """
    if not include_groups:
        return ""
    parts = [part.strip() for part in include_groups.split(",") if part.strip()]
    return ",".join(sorted(parts))


def _load_env(env_file: Optional[str] = None) -> None:
    """
    Load environment variables from a .env file, if present.

    This should be called before any Spotify API calls so that
    SPOTIFY_CLIENT_ID and SPOTIFY_CLIENT_SECRET are available.
    
    Args:
        env_file: Optional path to a specific .env file to load.
            If None, uses the default .env file.
    """
    if env_file:
        load_dotenv(env_file, override=True)
    else:
        # Only load once; dotenv is idempotent but we can avoid extra work.
        load_dotenv()
    
    # Apply request delay from environment if set
    delay_str = os.getenv("SPOTIFY_REQUEST_DELAY")
    if delay_str:
        try:
            set_request_delay(float(delay_str))
        except ValueError:
            pass  # Ignore invalid values


def _load_credentials(credentials_set: Optional[str] = None, env_file: Optional[str] = None) -> None:
    """
    Load Spotify credentials based on the specified credential set.
    
    Args:
        credentials_set: Which credential set to use:
            - "main" or None: Use SPOTIFY_CLIENT_ID and SPOTIFY_CLIENT_SECRET
            - "dev": Use SPOTIFY_CLIENT_ID_DEV and SPOTIFY_CLIENT_SECRET_DEV
        env_file: Optional path to a specific .env file to load first.
            If specified, shows which file was loaded.
    
    WARNING: This is for manual switching only. Do not implement automatic
    credential rotation as it may violate Spotify's terms of service.
    """
    # Load the env file if specified
    if env_file:
        _load_env(env_file)
        print(f"ℹ️  Loaded environment from: {env_file}")
    else:
        _load_env()
    
    if credentials_set == "dev":
        # Use dev credentials with _DEV suffix
        client_id = os.getenv("SPOTIFY_CLIENT_ID_DEV")
        client_secret = os.getenv("SPOTIFY_CLIENT_SECRET_DEV")
        
        if not client_id or not client_secret:
            raise SystemExit(
                "Error: Dev credentials not found. "
                "Please set SPOTIFY_CLIENT_ID_DEV and SPOTIFY_CLIENT_SECRET_DEV "
                "in your environment or .env file."
            )
        
        set_client_credentials(client_id, client_secret)
        print("ℹ️  Using DEV credentials (SPOTIFY_CLIENT_ID_DEV / SPOTIFY_CLIENT_SECRET_DEV)")
    elif credentials_set == "main" or credentials_set is None:
        # Use main credentials (default)
        # Clear any override to use environment variables
        set_client_credentials(None, None)
        # Verify main credentials are available
        client_id = os.getenv("SPOTIFY_CLIENT_ID")
        client_secret = os.getenv("SPOTIFY_CLIENT_SECRET")
        if not client_id or not client_secret:
            raise SystemExit(
                "Error: Main credentials not found. "
                "Please set SPOTIFY_CLIENT_ID and SPOTIFY_CLIENT_SECRET "
                "in your environment or .env file."
            )
        # Show which credentials are being used
        if env_file and "dev" in env_file.lower():
            print("ℹ️  Using credentials from .env.dev file (SPOTIFY_CLIENT_ID / SPOTIFY_CLIENT_SECRET)")
        else:
            print("ℹ️  Using MAIN credentials (SPOTIFY_CLIENT_ID / SPOTIFY_CLIENT_SECRET)")
    else:
        raise SystemExit(f"Error: Unknown credentials set '{credentials_set}'. Use 'main' or 'dev'.")


def _cmd_search(args: argparse.Namespace) -> NoReturn:
    _load_credentials(getattr(args, "credentials", None), getattr(args, "env_file", None))
    artists = search_artist(args.name, limit=args.limit, refresh_cache=args.refresh_cache)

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
    _load_credentials(getattr(args, "credentials", None), getattr(args, "env_file", None))

    artists = search_artist(args.name, limit=1, refresh_cache=args.refresh_cache)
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
    _load_credentials(getattr(args, "credentials", None), getattr(args, "env_file", None))

    artists = search_artist(args.name, limit=1, refresh_cache=args.refresh_cache)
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

    # Fetch all tracks in batch (uses cache and only requests missing ones)
    tracks = get_tracks_batch(track_ids)

    # Build adjacency map: adj[artist_id][neighbor_id] = {track_id, track_name}
    adj: dict[str, dict[str, dict[str, str]]] = {}
    artist_names: dict[str, str] = {}

    for info in tracks:
        track_id = info.get("track_id")
        track_name = info.get("track_name")
        artists_on_track = info.get("artists", []) or []

        # Verify the source artist is actually on this track
        # (needed because we might fetch tracks from albums where artist appears_on)
        ids: list[str] = []
        source_is_on_track = False
        for a in artists_on_track:
            if not isinstance(a, dict):
                continue
            aid = a.get("id")
            aname = a.get("name")
            if not aid:
                continue
            artist_names[aid] = aname or aid
            ids.append(aid)
            if aid == artist_id:
                source_is_on_track = True

        # Only process tracks where the source artist is actually listed
        if not source_is_on_track:
            continue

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


def _cmd_find_collab(args: argparse.Namespace) -> NoReturn:
    """
    Find collaboration tracks between two artists.
    
    Fetches artist A's tracks and filters for tracks where artist B appears.
    """
    _load_credentials(getattr(args, "credentials", None), getattr(args, "env_file", None))

    try:
        # Resolve artist A
        artist_a_results = search_artist(
            args.artist_a, limit=1, refresh_cache=args.refresh_cache
        )
        if not artist_a_results:
            print(f"No artist found matching {args.artist_a!r}.")
            raise SystemExit(1)

        artist_a = artist_a_results[0]
        artist_a_name = artist_a.get("name")
        artist_a_id = artist_a.get("id")

        if not artist_a_id:
            print(f"Artist A '{args.artist_a}' has no id.")
            raise SystemExit(1)

        # Resolve artist B
        artist_b_results = search_artist(
            args.artist_b, limit=1, refresh_cache=args.refresh_cache
        )
        if not artist_b_results:
            print(f"No artist found matching {args.artist_b!r}.")
            raise SystemExit(1)

        artist_b = artist_b_results[0]
        artist_b_name = artist_b.get("name")
        artist_b_id = artist_b.get("id")

        if not artist_b_id:
            print(f"Artist B '{args.artist_b}' has no id.")
            raise SystemExit(1)

        print(f"Artist A: {artist_a_name} (id: {artist_a_id})")
        print(f"Artist B: {artist_b_name} (id: {artist_b_id})")
        print()

        # Check if artist A's tracks are in cache (before fetching)
        from . import cache
        cached_tracks_before = cache.get_artist_tracks(
            track_list_key(artist_a_id, args.include_groups, args.max_tracks, args.market)
        )
        was_cached = cached_tracks_before is not None and not args.refresh_cache

        # Normalize include_groups for consistent caching
        include_groups = _normalize_include_groups(args.include_groups)
        
        # Fetch artist A's track IDs
        track_ids = get_artist_track_ids(
            artist_a_id,
            max_tracks=args.max_tracks,
            market=args.market,
            include_groups=include_groups,
            refresh_cache=args.refresh_cache,
        )

        if not track_ids:
            print(f"No tracks found for {artist_a_name}.")
            raise SystemExit(0)

        # Determine if tracks came from cache or network
        if args.refresh_cache:
            tracks_source = "network (--refresh-cache enabled)"
        elif was_cached:
            tracks_source = "cache"
        else:
            # Tracks were fetched and cached during get_artist_track_ids
            tracks_source = "network (now cached)"

        print(f"Found {len(track_ids)} tracks for {artist_a_name} ({tracks_source})")
        print()

        # Batch fetch track details
        tracks = get_tracks_batch(track_ids)

        # Filter tracks where artist B appears
        matching_tracks = []
        for track in tracks:
            if not isinstance(track, dict):
                continue
            track_artists = track.get("artists", [])
            if not isinstance(track_artists, list):
                continue

            # Check if artist B is in the track's artists
            for artist in track_artists:
                if not isinstance(artist, dict):
                    continue
                if artist.get("id") == artist_b_id:
                    matching_tracks.append(track)
                    break

        # Print results
        if not matching_tracks:
            print(f"No collaboration tracks found between {artist_a_name} and {artist_b_name}.")
            raise SystemExit(0)

        print(f"Found {len(matching_tracks)} collaboration track(s):")
        print()
        for idx, track in enumerate(matching_tracks, start=1):
            track_id = track.get("track_id", "")
            track_name = track.get("track_name", "")
            track_artists = track.get("artists", [])

            # Build artist list
            artist_names = []
            for artist in track_artists:
                if not isinstance(artist, dict):
                    continue
                name = artist.get("name", "")
                if name:
                    artist_names.append(name)

            print(f"{idx}. {track_name}")
            print(f"   Track ID: {track_id}")
            print(f"   Artists: {', '.join(artist_names) if artist_names else 'Unknown'}")
            print()

        raise SystemExit(0)
    except (SpotifyRateLimited, SpotifyFetchFailed) as exc:
        print(f"\nError: {exc}")
        raise SystemExit(1)


def _cmd_edge(args: argparse.Namespace) -> NoReturn:
    """
    Debug command to check if an edge exists between two artists.
    
    Uses the same neighbor generation code path as compute to verify edges.
    """
    _load_credentials(getattr(args, "credentials", None), getattr(args, "env_file", None))

    try:
        # Resolve artist A
        artist_a_results = search_artist(
            args.artist_a, limit=1, refresh_cache=args.refresh_cache
        )
        if not artist_a_results:
            print(f"No artist found matching {args.artist_a!r}.")
            raise SystemExit(1)

        artist_a = artist_a_results[0]
        artist_a_name = artist_a.get("name")
        artist_a_id = artist_a.get("id")

        if not artist_a_id:
            print(f"Artist A '{args.artist_a}' has no id.")
            raise SystemExit(1)

        # Resolve artist B
        artist_b_results = search_artist(
            args.artist_b, limit=1, refresh_cache=args.refresh_cache
        )
        if not artist_b_results:
            print(f"No artist found matching {args.artist_b!r}.")
            raise SystemExit(1)

        artist_b = artist_b_results[0]
        artist_b_name = artist_b.get("name")
        artist_b_id = artist_b.get("id")

        if not artist_b_id:
            print(f"Artist B '{args.artist_b}' has no id.")
            raise SystemExit(1)

        print(f"Artist A: {artist_a_name} (id: {artist_a_id})")
        print(f"Artist B: {artist_b_name} (id: {artist_b_id})")
        print()

        # Build neighbors for artist A using the same code path as compute
        from .spotify_client import get_artist_neighbors

        # Normalize include_groups for consistent caching
        include_groups = _normalize_include_groups(args.include_groups)
        
        # Track how many tracks were processed
        # We need to manually count since get_artist_neighbors doesn't return this
        # So we'll fetch tracks first to count them
        track_ids = get_artist_track_ids(
            artist_a_id,
            max_tracks=args.max_tracks,
            market=args.market,
            include_groups=include_groups,
            refresh_cache=args.refresh_cache,
        )

        if not track_ids:
            print(f"No tracks found for {artist_a_name}.")
            print("Edge not found: No tracks to process.")
            raise SystemExit(0)

        # Fetch tracks to count how many were processed (where artist A is actually on the track)
        tracks = get_tracks_batch(track_ids)
        tracks_processed = 0
        for track in tracks:
            if not isinstance(track, dict):
                continue
            artists_on_track = track.get("artists", []) or []
            # Check if artist A is on this track
            for artist in artists_on_track:
                if not isinstance(artist, dict):
                    continue
                if artist.get("id") == artist_a_id:
                    tracks_processed += 1
                    break

        # Now get neighbors using the same function compute uses
        neighbors = get_artist_neighbors(
            artist_a_id,
            max_tracks=args.max_tracks,
            include_groups=include_groups,
            market=args.market,
            refresh_cache=args.refresh_cache,
        )

        # Check if artist B is in the neighbor map
        if artist_b_id in neighbors:
            edge_info = neighbors[artist_b_id]
            track_name = edge_info.get("track_name", "")
            track_id = edge_info.get("track_id", "")
            print(f"✓ Edge found!")
            print(f"  Connecting track: '{track_name}'")
            print(f"  Track ID: {track_id}")
        else:
            print("✗ Edge not found")
            print(f"  Tracks processed: {tracks_processed}")
            print(f"  Neighbors produced: {len(neighbors)}")

        raise SystemExit(0)
    except (SpotifyRateLimited, SpotifyFetchFailed) as exc:
        print(f"\nError: {exc}")
        raise SystemExit(1)


WIDER_PHASE_SECONDS = 15  # how long phases 2 and 3 may each look for a shorter route


def _compute_widening(
    source_id: str,
    target_id: str,
    source_name: str,
    target_name: str,
    max_depth: int,
    max_nodes: int,
    market: str = "US",
    json_mode: bool = False,
) -> tuple[Optional[List[Dict[str, str]]], List[Dict[str, Any]]]:
    """
    Progressive widening search: 3 phases with increasing coverage.
    
    Phase 1: album,single, max_tracks=50
    Phase 2: album,single,appears_on, max_tracks=150
    Phase 3: album,single,appears_on,compilation, max_tracks=400
    
    Each phase searches up to min(current_max_depth, L-1) if path found in previous phase.
    Stops early if path length <= 2: both chosen artists are read in full from
    the first phase on, so a shorter route would already have been found.

    Phases 2 and 3 look for something shorter for a limited time. If Spotify
    slows us down meanwhile, the route already found is returned.
    
    Note: --include-groups and --max-tracks flags are ignored when --widen is enabled,
    as widening uses its own phase-specific values.
    """
    phases = [
        {
            "name": "Phase 1",
            "include_groups": _normalize_include_groups("album,single"),
            "max_tracks": 50,
        },
        {
            "name": "Phase 2",
            "include_groups": _normalize_include_groups("album,single,appears_on"),
            "max_tracks": 150,
        },
        {
            "name": "Phase 3",
            "include_groups": _normalize_include_groups("album,single,appears_on,compilation"),
            "max_tracks": 400,
        },
    ]

    best_path: Optional[List[Dict[str, str]]] = None
    current_max_depth = max_depth
    deadline: Optional[float] = None
    phases_info: List[Dict[str, any]] = []

    if not json_mode:
        print("Progressive widening search mode:")
        print("=" * 60)

    for phase_idx, phase in enumerate(phases, start=1):
        if not json_mode:
            print(f"\n{phase['name']}: {phase['include_groups']}, max_tracks={phase['max_tracks']}")
            print(f"  max_depth={current_max_depth}, max_nodes={max_nodes}")

        # Reset stats for this phase
        reset_stats()
        phase_start = time.time()

        if phase_idx > 1:
            deadline = time.monotonic() + WIDER_PHASE_SECONDS

        try:
            path, stats = shortest_path(
                source_artist_id=source_id,
                target_artist_id=target_id,
                max_depth=current_max_depth,
                max_nodes=max_nodes,
                max_tracks=phase["max_tracks"],
                include_groups=phase["include_groups"],
                market=market,
                full_ends=True,
                deadline=deadline,
            )
        except (SpotifyRateLimited, SpotifyFetchFailed):
            if best_path is not None:
                break  # keep the route we have
            # Re-raise to be handled by outer try/except
            raise

        phase_duration = time.time() - phase_start
        phase_stats = get_stats()

        # Collect phase info for JSON
        phase_info = {
            "name": phase["name"],
            "include_groups": phase["include_groups"],
            "max_tracks": phase["max_tracks"],
            "max_depth": current_max_depth,
            "duration": round(phase_duration, 2),
            "nodes_visited": stats.get("nodes_visited", 0),
            "api_calls": phase_stats.get("api_calls", 0),
            "rate_limits": phase_stats.get("rate_limits", 0),
            "path_found": path is not None,
            "path_length": len(path) if path else 0,
        }
        phases_info.append(phase_info)

        if not json_mode:
            # Print phase stats
            print(f"  Duration: {phase_duration:.2f}s")
            print(f"  Nodes visited: {stats['nodes_visited']}")
            print(f"  API calls: {phase_stats['api_calls']}")
            print(f"  Rate limit incidents: {phase_stats['rate_limits']}")
            
            # Warn if rate limits are accumulating
            if phase_stats['rate_limits'] > 0:
                rate_limit_ratio = phase_stats['rate_limits'] / max(phase_stats['api_calls'], 1)
                if rate_limit_ratio > 0.1:  # More than 10% of calls hit rate limits
                    print(
                        f"  ⚠️  WARNING: {rate_limit_ratio:.1%} of API calls hit rate limits. "
                        f"Consider reducing --max-tracks or using cached data."
                    )
                if phase_stats['rate_limits'] >= 5:
                    print(
                        f"  ⚠️  WARNING: High rate limit count ({phase_stats['rate_limits']}). "
                        f"You may be approaching Spotify's rate limit threshold."
                    )

        if path is not None:
            path_length = len(path)
            if not json_mode:
                print(f"  ✓ Path found: {path_length} steps")
            best_path = path

            # Stop early if path is very short
            if path_length <= 2:
                if not json_mode:
                    print(f"\n  Early stop: path length {path_length} <= 2")
                break

            # Next phase should search for shorter paths
            current_max_depth = min(current_max_depth, path_length - 1)
            if current_max_depth < 2:
                if not json_mode:
                    print(f"\n  Stopping: max_depth would be < 2")
                break
        else:
            if not json_mode:
                print(f"  ✗ No path found")

    if not json_mode:
        print("\n" + "=" * 60)
        
        # Print summary of rate limits across all phases
        final_stats = get_stats()
        if final_stats['rate_limits'] > 0:
            print(f"\n⚠️  Rate Limit Summary: {final_stats['rate_limits']} total incidents across all phases")
            if final_stats['rate_limits'] >= 10:
                print(
                    "   Consider:"
                    "\n   - Using --refresh-cache=false to rely on cached data"
                    "\n   - Reducing --max-tracks to make fewer API calls"
                    "\n   - Waiting before running again to let rate limits reset"
                    "\n   - Using --request-delay to slow down requests"
                )
            elif final_stats['rate_limits'] >= 3:
                print(
                    "   Tip: Rate limits detected. Consider using cached data (--refresh-cache=false) "
                    "or reducing --max-tracks."
                )

    if best_path is None:
        if not json_mode:
            print(f"\nNo path found from {source_name} to {target_name} across all phases.")
            raise SystemExit(1)
        return None, phases_info  # a caller, not a terminal: never exit the web server

    if not json_mode:
        print(f"\nBest path found ({len(best_path)} steps):")
        for idx, step in enumerate(best_path, start=1):
            artist_name = step.get("artist_name")
            via_track = step.get("via_track_name")
            next_artist = step.get("next_artist_name")
            print(f"  {idx}. {artist_name} -> {next_artist} via '{via_track}'")

    return best_path, phases_info


def _cmd_web(args: argparse.Namespace) -> NoReturn:
    """Start the web interface server."""
    from .web import run_web_server
    run_web_server(
        host=args.host,
        port=args.port,
        debug=args.debug,
        credentials=args.credentials,
        env_file=getattr(args, "env_file", None),
    )


def _cmd_api(args: argparse.Namespace) -> NoReturn:
    """Start the FastAPI backend server."""
    from .api import run_api_server
    # Note: Credentials are now loaded via config module in run_api_server
    # The --credentials and --env-file flags are passed through to run_api_server
    env_file = getattr(args, "env_file", None)
    run_api_server(host=args.host, port=args.port, reload=args.reload, env_file=env_file)


def _resolve_target_artist(
    target_name: Optional[str] = None,
    target_id: Optional[str] = None,
    refresh_cache: bool = False,
    search_artist_fn: Optional[Callable] = None,
    get_artist_fn: Optional[Callable] = None,
) -> tuple[str, str]:
    """
    Resolve target artist to (artist_id, artist_name).
    
    Args:
        target_name: Artist name to search for (if target_id not provided)
        target_id: Direct artist ID to use (skips search if provided)
        refresh_cache: Whether to bypass cache for search
        search_artist_fn: Optional function to use for searching (for testing)
        get_artist_fn: Optional function to use for getting artist by ID (for testing)
    
    Returns:
        Tuple of (artist_id, artist_name)
    """
    if search_artist_fn is None:
        try:
            from .provider import search_artist as search_artist_fn
        except RuntimeError:
            # Provider not initialized, fall back to spotify_client
            from .spotify_client import search_artist as search_artist_fn
    if get_artist_fn is None:
        try:
            from .provider import get_artist as get_artist_fn
        except RuntimeError:
            # Provider not initialized, fall back to spotify_client
            from .spotify_client import get_artist as get_artist_fn
    
    if target_id:
        # Use provided ID directly, but still fetch name for display
        try:
            artist_info = get_artist_fn(target_id)
            artist_name = artist_info.get("name") if isinstance(artist_info, dict) else target_id
            return target_id, artist_name
        except Exception:
            # If we can't fetch the name, use the ID
            return target_id, target_id
    
    if not target_name:
        target_name = "Drake"  # Default
    
    # Search for the target artist
    results = search_artist_fn(target_name, limit=10, refresh_cache=refresh_cache)
    if not results:
        raise SystemExit(f"Could not find target artist '{target_name}' in Spotify.")
    
    # Deterministic selection: prefer exact case-insensitive match, else highest popularity
    target_lower = target_name.lower()
    exact_matches = []
    best_popularity = -1
    best_match = None
    
    for artist in results:
        if not isinstance(artist, dict):
            continue
        name = artist.get("name", "")
        popularity = artist.get("popularity", 0)
        
        # Check for exact case-insensitive match
        if name.lower() == target_lower:
            exact_matches.append(artist)
        
        # Track highest popularity as fallback
        if popularity > best_popularity:
            best_popularity = popularity
            best_match = artist
    
    # If we have exact matches, prefer exact case match, else first exact match
    if exact_matches:
        # Prefer exact case match if available
        for artist in exact_matches:
            if artist.get("name", "") == target_name:
                selected = artist
                break
        else:
            # No exact case match, use first case-insensitive match
            selected = exact_matches[0]
    else:
        # No exact match, use highest popularity
        selected = best_match
    
    if not selected:
        raise SystemExit(f"Could not find target artist '{target_name}' in Spotify.")
    
    artist_id = selected.get("id")
    artist_name = selected.get("name", target_name)
    
    if not artist_id:
        raise SystemExit(f"Target artist '{target_name}' has no id.")
    
    return artist_id, artist_name


def _enrich_path_with_images(
    path: Optional[List[Dict[str, str]]],
    source_id: str,
    target_id: str,
) -> tuple[Optional[Dict[str, Any]], Optional[Dict[str, Any]], List[Dict[str, Any]]]:
    """
    Enrich path with artist images and track cover art.
    
    Returns:
        (source_info, target_info, enriched_path)
    """
    # Use the configured provider so sample-data mode never calls Spotify. The
    # CLI doesn't set one up, so it falls back to the Spotify client.
    from . import provider, spotify_client
    from .musicbrainz import is_musicbrainz_id
    get_artist = provider._get_artist_fn or spotify_client.get_artist
    get_tracks_batch = provider._get_tracks_batch_fn or spotify_client.get_tracks_batch
    
    # Fetch source and target artist images
    source_info = None
    target_info = None
    try:
        source_data = get_artist(source_id)
        source_info = {
            "id": source_data.get("id"),
            "name": source_data.get("name"),
            "image_url": source_data.get("image_url"),
        }
    except Exception:
        source_info = {"id": source_id, "name": "", "image_url": None}
    
    try:
        target_data = get_artist(target_id)
        target_info = {
            "id": target_data.get("id"),
            "name": target_data.get("name"),
            "image_url": target_data.get("image_url"),
        }
    except Exception:
        target_info = {"id": target_id, "name": "", "image_url": None}
    
    # Enrich path with track cover art and artist images
    enriched_path = []
    if path:
        # Collect all track IDs from path
        # MusicBrainz songs have no Spotify id, and one bad id fails the whole request.
        track_ids = [
            step["track_id"] for step in path
            if step.get("track_id") and not is_musicbrainz_id(step["track_id"])
        ]
        
        # Fetch track details to get album cover art and artist IDs
        track_map = {}
        # Map artist name -> artist_id, from the path itself and then from track data
        artist_id_map = {}
        for step in path:
            for name_key, id_key in (("artist_name", "artist_id"), ("next_artist_name", "next_artist_id")):
                if step.get(name_key) and step.get(id_key) and not is_musicbrainz_id(step[id_key]):
                    artist_id_map[step[name_key]] = step[id_key]
        
        if track_ids:
            try:
                tracks_data = get_tracks_batch(track_ids)
                for track_data in tracks_data:
                    track_id = track_data.get("track_id")
                    if track_id:
                        track_map[track_id] = track_data
                        # Extract artist IDs from track
                        artists = track_data.get("artists", [])
                        for artist in artists:
                            if isinstance(artist, dict):
                                artist_name = artist.get("name")
                                artist_id = artist.get("id")
                                if artist_name and artist_id:
                                    artist_id_map[artist_name] = artist_id
            except Exception as e:
                # Log error but continue - missing covers are handled gracefully
                import sys
                print(f"[WARNING] Failed to fetch track details for enrichment: {e}", file=sys.stderr)
        
        # Fetch images for intermediate artists
        artist_image_map = {}
        for artist_name, artist_id in artist_id_map.items():
            try:
                artist_data = get_artist(artist_id)
                artist_image_map[artist_name] = artist_data.get("image_url")
            except Exception:
                artist_image_map[artist_name] = None
        
        # Build enriched path
        for step in path:
            track_id = step.get("track_id", "")
            track_data = track_map.get(track_id, {})
            from_artist_name = step.get("artist_name", "")
            to_artist_name = step.get("next_artist_name", "")
            
            enriched_path.append({
                "from_artist": from_artist_name,
                "to_artist": to_artist_name,
                "track_id": track_id,
                "track_name": step.get("via_track_name", ""),
                "cover_url": track_data.get("album_cover_url"),  # Use cover_url as per PathViewer requirements
                "from_artist_image_url": artist_image_map.get(from_artist_name),
                "to_artist_image_url": artist_image_map.get(to_artist_name),
            })
    
    return source_info, target_info, enriched_path


def _format_json_output(
    source_id: str,
    source_name: str,
    target_id: str,
    target_name: str,
    path: Optional[List[Dict[str, str]]],
    stats: Dict[str, int],
    api_stats: Dict[str, int],
    duration: float,
    phases: Optional[List[Dict[str, Any]]] = None,
    enrich_images: bool = True,
) -> str:
    """
    Format compute results as JSON.
    
    Args:
        source_id: Source artist ID
        source_name: Source artist name
        target_id: Target artist ID
        target_name: Target artist name
        path: List of path steps (None if no path found)
        stats: BFS stats dict with 'nodes_visited'
        api_stats: API stats dict with 'api_calls', 'rate_limits'
        duration: Total duration in seconds
        phases: Optional list of phase information for widen mode
        enrich_images: If True, fetch artist images and track cover art
    
    Returns:
        JSON string
    """
    # Enrich with images if requested
    if enrich_images and path:
        source_info, target_info, enriched_path = _enrich_path_with_images(
            path, source_id, target_id
        )
        source_image_url = source_info.get("image_url") if source_info else None
        target_image_url = target_info.get("image_url") if target_info else None
        json_path = enriched_path
    else:
        # Transform path to JSON format without images
        source_image_url = None
        target_image_url = None
        json_path = []
        if path:
            for step in path:
                json_path.append({
                    "from_artist": step.get("artist_name", ""),
                    "to_artist": step.get("next_artist_name", ""),
                    "track_id": step.get("track_id", ""),
                    "track_name": step.get("via_track_name", ""),
                })
    
    output = {
        "source": {
            "id": source_id,
            "name": source_name,
            "image_url": source_image_url,
        },
        "target": {
            "id": target_id,
            "name": target_name,
            "image_url": target_image_url,
        },
        "steps": len(path) if path else 0,
        "path": json_path,
        "stats": {
            "nodes_visited": stats.get("nodes_visited", 0),
            "api_calls": api_stats.get("api_calls", 0),
            "cache_hits": 0,  # TODO: Track cache hits if needed
            "duration": round(duration, 2),
            "phases": phases if phases else [],
        },
    }
    
    return json.dumps(output, indent=2)


def _cmd_compute(args: argparse.Namespace) -> NoReturn:
    """
    Compute shortest path from given artist to target artist using BFS.
    """
    _load_credentials(getattr(args, "credentials", None), getattr(args, "env_file", None))

    # Apply CLI flags for request configuration
    if args.request_delay is not None:
        set_request_delay(args.request_delay)
    if args.debug_http:
        set_debug_http(True)

    try:
        # Track start time for duration
        start_time = time.time()
        
        # Resolve source artist
        artists = search_artist(args.name, limit=1, refresh_cache=args.refresh_cache)
        if not artists:
            if getattr(args, "json", False):
                # JSON output for error case
                error_output = {
                    "error": f"No artist found matching {args.name!r}.",
                    "source": None,
                    "target": None,
                    "steps": 0,
                    "path": [],
                    "stats": {},
                }
                print(json.dumps(error_output, indent=2))
            else:
                print(f"No artist found matching {args.name!r}.")
            raise SystemExit(1)

        source_artist = artists[0]
        source_name = source_artist.get("name")
        source_id = source_artist.get("id")

        if not source_id:
            if getattr(args, "json", False):
                error_output = {
                    "error": "Resolved source artist has no id.",
                    "source": None,
                    "target": None,
                    "steps": 0,
                    "path": [],
                    "stats": {},
                }
                print(json.dumps(error_output, indent=2))
            else:
                print("Resolved source artist has no id.")
            raise SystemExit(1)

        # Resolve target artist
        target_id, target_name = _resolve_target_artist(
            target_name=args.target if hasattr(args, "target") else None,
            target_id=args.target_id if hasattr(args, "target_id") else None,
            refresh_cache=args.refresh_cache,
        )

        if not getattr(args, "json", False):
            print(f"Source: {source_name} (id: {source_id})")
            print(f"Target: {target_name} (id: {target_id})")

        # Determine search mode: fast (default) or widen
        # Fast mode is default: Phase 1 only (album,single, max_tracks=50)
        use_widen = getattr(args, "widen", False)
        use_fast = getattr(args, "fast", False) or not use_widen  # Fast is default if widen not set

        # Fast path: Check if target is a direct neighbor of source
        # Use the same code path as BFS to build neighbors
        try:
            if use_widen:
                # For widen mode, check with Phase 1 parameters (most restrictive)
                include_groups = _normalize_include_groups("album,single")
                max_tracks = 50
                market = getattr(args, "market", "US")
            else:
                # Fast mode (default): Phase 1 parameters
                include_groups = _normalize_include_groups(
                    getattr(args, "include_groups", "album,single")
                )
                max_tracks = getattr(args, "max_tracks", 50)
                market = getattr(args, "market", "US")
            
            source_neighbors = get_artist_neighbors(
                source_id,
                max_tracks=max_tracks,
                include_groups=include_groups,
                market=market,
                refresh_cache=args.refresh_cache,
            )
            
            if target_id in source_neighbors:
                # Direct connection found!
                edge_info = source_neighbors[target_id]
                track_name = edge_info.get("track_name", "")
                track_id = edge_info.get("track_id", "")
                
                # Build 1-step path
                path = [
                    {
                        "artist_name": source_name,
                        "via_track_name": track_name,
                        "next_artist_name": target_name,
                        "track_id": track_id,
                    }
                ]
                
                # Collect stats for JSON output
                duration = time.time() - start_time
                reset_stats()  # Reset to get accurate stats for this operation
                api_stats = get_stats()
                bfs_stats = {"nodes_visited": 2}  # Source and target
                
                # Cache and output direct connection result
                if getattr(args, "json", False):
                    json_output_str = _format_json_output(
                        source_id=source_id,
                        source_name=source_name,
                        target_id=target_id,
                        target_name=target_name,
                        path=path,
                        stats=bfs_stats,
                        api_stats=api_stats,
                        duration=duration,
                        phases=None,
                    )
                    result_dict = json.loads(json_output_str)
                    cache.set_compute_result_cache(
                        source_id=source_id,
                        target_id=target_id,
                        mode="widen" if use_widen else "fast",
                        max_depth=args.max_depth,
                        max_nodes=args.max_nodes,
                        max_tracks=max_tracks,
                        include_groups=include_groups,
                        market=market,
                        refine=getattr(args, "refine", False),
                        result=result_dict,
                    )
                    print(json_output_str)
                else:
                    print(f"\n✓ Direct connection found!")
                    print(f"Path found (1 step):")
                    print(f"  {source_name} -> {target_name} via '{track_name}'")
                raise SystemExit(0)
        except (SpotifyRateLimited, SpotifyFetchFailed):
            # If we can't fetch neighbors, continue with BFS
            # This allows BFS to handle rate limits more gracefully
            pass

        # Reset stats before BFS
        reset_stats()
        
        if use_widen:
            # Progressive widening mode: 3 phases
            # Note: --include-groups and --max-tracks are ignored when --widen is enabled
            # Market parameter is still used
            market = getattr(args, "market", "US")
            path, phases_info = _compute_widening(
                source_id=source_id,
                target_id=target_id,
                source_name=source_name,
                target_name=target_name,
                max_depth=args.max_depth,
                max_nodes=args.max_nodes,
                market=market,
                json_mode=getattr(args, "json", False),
            )
            duration = time.time() - start_time
            api_stats = get_stats()
            # For widen mode, nodes_visited is sum across phases
            total_nodes = sum(phase.get("nodes_visited", 0) for phase in phases_info) if phases_info else 0
            bfs_stats = {"nodes_visited": total_nodes}
        else:
            # Fast mode (default): Phase 1 only (album,single, max_tracks=50)
            include_groups = _normalize_include_groups(
                getattr(args, "include_groups", "album,single")
            )
            max_tracks = getattr(args, "max_tracks", 50)
            market = getattr(args, "market", "US")
            
            if not getattr(args, "json", False):
                print(
                    f"Fast mode: Searching with max_depth={args.max_depth}, "
                    f"max_nodes={args.max_nodes}, max_tracks={max_tracks}, "
                    f"include_groups={include_groups}, market={market}..."
                )
            path, stats = shortest_path(
                source_artist_id=source_id,
                target_artist_id=target_id,
                max_depth=args.max_depth,
                max_nodes=args.max_nodes,
                max_tracks=max_tracks,
                include_groups=include_groups,
                market=market,
            )
            duration = time.time() - start_time
            api_stats = get_stats()
            bfs_stats = stats
            phases_info = None

            if path is None:
                if getattr(args, "json", False):
                    # JSON output for no path found
                    json_output_str = _format_json_output(
                        source_id=source_id,
                        source_name=source_name,
                        target_id=target_id,
                        target_name=target_name,
                        path=None,
                        stats=bfs_stats,
                        api_stats=api_stats,
                        duration=duration,
                        phases=phases_info,
                    )
                    result_dict = json.loads(json_output_str)
                    # Cache no-path result
                    cache.set_compute_result_cache(
                        source_id=source_id,
                        target_id=target_id,
                        mode="fast",
                        max_depth=args.max_depth,
                        max_nodes=args.max_nodes,
                        max_tracks=max_tracks,
                        include_groups=include_groups,
                        market=market,
                        refine=getattr(args, "refine", False),
                        result=result_dict,
                    )
                    print(json_output_str)
                else:
                    print(f"No path found from {source_name} to {target_name} within limits.")
                raise SystemExit(1)

            if not getattr(args, "json", False):
                print(f"\nPath found ({len(path)} steps):")
                for idx, step in enumerate(path, start=1):
                    artist_name = step.get("artist_name")
                    via_track = step.get("via_track_name")
                    next_artist = step.get("next_artist_name")
                    print(f"  {idx}. {artist_name} -> {next_artist} via '{via_track}'")

        # Run subpath refinement if requested
        use_refine = getattr(args, "refine", False)
        if use_refine and path:
            from .path_refinement import refine_path_subpaths
            
            original_length = len(path)
            if not getattr(args, "json", False):
                print(f"\nRunning subpath refinement...")
            
            # Use Phase 3 parameters for refinement (most permissive)
            refined_path, improvement_desc = refine_path_subpaths(
                path=path,
                source_id=source_id,
                target_id=target_id,
                max_depth=args.max_depth,
                max_nodes=args.max_nodes,
                max_tracks=400,  # Phase 3 max_tracks
                include_groups="album,single,appears_on,compilation",  # Phase 3 include_groups
                market=getattr(args, "market", "US"),
                time_budget_seconds=8.0,
            )
            
            if len(refined_path) < original_length and improvement_desc:
                path = refined_path
                if not getattr(args, "json", False):
                    print(
                        f"Refinement improved path from {original_length} steps → {len(refined_path)} steps {improvement_desc}"
                    )
            elif not getattr(args, "json", False):
                print(f"Refinement did not find any improvements.")

        # Output JSON if requested
        if getattr(args, "json", False):
            json_output_str = _format_json_output(
                source_id=source_id,
                source_name=source_name,
                target_id=target_id,
                target_name=target_name,
                path=path,
                stats=bfs_stats,
                api_stats=api_stats,
                duration=duration,
                phases=phases_info,
            )
            result_dict = json.loads(json_output_str)
            # Cache the result
            cache.set_compute_result_cache(
                source_id=source_id,
                target_id=target_id,
                mode="widen" if use_widen else "fast",
                max_depth=args.max_depth,
                max_nodes=args.max_nodes,
                max_tracks=None if use_widen else getattr(args, "max_tracks", 50),
                include_groups=None if use_widen else _normalize_include_groups(
                    getattr(args, "include_groups", "album,single")
                ),
                market=getattr(args, "market", "US"),
                refine=getattr(args, "refine", False),
                result=result_dict,
            )
            print(json_output_str)
        else:
            # Cache the result even for non-JSON output
            result_dict = json.loads(_format_json_output(
                source_id=source_id,
                source_name=source_name,
                target_id=target_id,
                target_name=target_name,
                path=path,
                stats=bfs_stats,
                api_stats=api_stats,
                duration=duration,
                phases=phases_info,
                enrich_images=False,  # Skip image enrichment for caching non-JSON results
            ))
            cache.set_compute_result_cache(
                source_id=source_id,
                target_id=target_id,
                mode="widen" if use_widen else "fast",
                max_depth=args.max_depth,
                max_nodes=args.max_nodes,
                max_tracks=None if use_widen else getattr(args, "max_tracks", 50),
                include_groups=None if use_widen else _normalize_include_groups(
                    getattr(args, "include_groups", "album,single")
                ),
                market=getattr(args, "market", "US"),
                refine=getattr(args, "refine", False),
                result=result_dict,
            )

        raise SystemExit(0)
    except SpotifyRateLimited as exc:
        print(f"\n{exc}")
        print(
            "\n💡 Suggestions:"
            "\n   - Wait for the rate limit to reset (check Retry-After time above)"
            "\n   - Use --refresh-cache=false to rely on cached data instead of making new API calls"
            "\n   - Reduce --max-tracks to make fewer API calls per artist"
            "\n   - Increase --request-delay to slow down request rate"
            "\n   - Try again later when rate limits have reset"
        )
        raise SystemExit(2)
    except SpotifyFetchFailed as exc:
        print(
            f"\nSearch aborted due to Spotify rate limiting/network errors; "
            f"results incomplete.\n"
            f"Error: {exc.message}"
        )
        raise SystemExit(1)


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
    search.add_argument(
        "--refresh-cache",
        action="store_true",
        help="Bypass local cache when searching for artists.",
    )
    search.add_argument(
        "--credentials",
        choices=["main", "dev"],
        default="main",
        help="Which credential set to use: 'main' (default) or 'dev'. "
        "Dev uses SPOTIFY_CLIENT_ID_DEV and SPOTIFY_CLIENT_SECRET_DEV.",
    )
    search.add_argument(
        "--env-file",
        type=str,
        help="Path to a specific .env file to load (e.g., .env.dev). "
        "Overrides default .env file.",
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
    tracks.add_argument(
        "--refresh-cache",
        action="store_true",
        help="Bypass local cache for artist lookups.",
    )
    tracks.add_argument(
        "--credentials",
        choices=["main", "dev"],
        default="main",
        help="Which credential set to use: 'main' (default) or 'dev'. "
        "Dev uses SPOTIFY_CLIENT_ID_DEV and SPOTIFY_CLIENT_SECRET_DEV.",
    )
    tracks.add_argument(
        "--env-file",
        type=str,
        help="Path to a specific .env file to load (e.g., .env.dev). "
        "Overrides default .env file.",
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
    neighbors.add_argument(
        "--refresh-cache",
        action="store_true",
        help="Bypass local cache for artist lookups.",
    )
    neighbors.add_argument(
        "--credentials",
        choices=["main", "dev"],
        default="main",
        help="Which credential set to use: 'main' (default) or 'dev'. "
        "Dev uses SPOTIFY_CLIENT_ID_DEV and SPOTIFY_CLIENT_SECRET_DEV.",
    )
    neighbors.add_argument(
        "--env-file",
        type=str,
        help="Path to a specific .env file to load (e.g., .env.dev). "
        "Overrides default .env file.",
    )
    neighbors.set_defaults(func=_cmd_neighbors)

    compute = subparsers.add_parser(
        "compute",
        help="Compute shortest path from a source artist to a target artist.",
    )
    compute.add_argument("name", help="Source artist name.")
    compute.add_argument(
        "--target",
        type=str,
        default="Drake",
        help="Target artist name to search for (default: 'Drake').",
    )
    compute.add_argument(
        "--target-id",
        type=str,
        default=None,
        help="Target artist ID (skips name search if provided).",
    )
    compute.add_argument(
        "--max-depth",
        type=int,
        default=6,
        help="Maximum BFS depth (default: 6).",
    )
    # Create mutually exclusive group for --fast and --widen
    search_mode_group = compute.add_mutually_exclusive_group()
    search_mode_group.add_argument(
        "--fast",
        action="store_true",
        help="Use fast search mode: Phase 1 only (album,single, max_tracks=50). "
        "This is the default mode. Faster but may miss paths that require appears_on or compilation tracks.",
    )
    search_mode_group.add_argument(
        "--widen",
        action="store_true",
        help="Use progressive widening search strategy (3 phases with increasing coverage). "
        "Slower but more thorough: Phase 1 (album,single, 50 tracks), "
        "Phase 2 (adds appears_on, 150 tracks), Phase 3 (adds compilation, 400 tracks). "
        "When enabled, --include-groups and --max-tracks are ignored in favor of phase-specific values.",
    )
    
    compute.add_argument(
        "--include-groups",
        type=str,
        default="album,single",
        help="Album types to include. "
        "Default: 'album,single' (fast mode). "
        "Ignored when --widen is enabled (widening uses its own phase-specific values).",
    )
    compute.add_argument(
        "--max-tracks",
        type=int,
        default=50,
        help="Maximum tracks per artist when expanding. "
        "Default: 50 (fast mode). "
        "Ignored when --widen is enabled (widening uses its own phase-specific values).",
    )
    compute.add_argument(
        "--market",
        type=str,
        default="US",
        help="Market code for track availability (default: 'US').",
    )
    compute.add_argument(
        "--max-nodes",
        type=int,
        default=20000,
        help="Maximum nodes to expand (default: 20000).",
    )
    compute.add_argument(
        "--refresh-cache",
        action="store_true",
        help="Bypass local cache for artist lookups.",
    )
    compute.add_argument(
        "--request-delay",
        type=float,
        default=None,
        help="Minimum delay between Spotify API requests in seconds (default: 0.2, or SPOTIFY_REQUEST_DELAY env var).",
    )
    compute.add_argument(
        "--debug-http",
        action="store_true",
        help="Print HTTP request debugging information (endpoint, status, retries, sleep time).",
    )
    compute.add_argument(
        "--credentials",
        choices=["main", "dev"],
        default="main",
        help="Which credential set to use: 'main' (default) or 'dev'. "
        "Dev uses SPOTIFY_CLIENT_ID_DEV and SPOTIFY_CLIENT_SECRET_DEV. "
        "WARNING: Manual switching only - do not automate credential rotation.",
    )
    compute.add_argument(
        "--env-file",
        type=str,
        help="Path to a specific .env file to load (e.g., .env.dev). "
        "Overrides default .env file. Useful for loading dev credentials from .env.dev.",
    )
    compute.add_argument(
        "--json",
        action="store_true",
        help="Output results as machine-readable JSON instead of formatted text.",
    )
    compute.add_argument(
        "--refine",
        action="store_true",
        default=False,
        help="Run subpath refinement after search completes. "
        "Attempts to shorten the found path by replacing subpaths with shorter alternatives. "
        "This can find paths that are shorter than the initial BFS result, but adds significant runtime. "
        "Only effective when used with --widen.",
    )
    compute.set_defaults(func=_cmd_compute)

    web = subparsers.add_parser(
        "web",
        help="Start the web interface server.",
    )
    web.add_argument(
        "--host",
        type=str,
        default="127.0.0.1",
        help="Host to bind to (default: 127.0.0.1).",
    )
    web.add_argument(
        "--port",
        type=int,
        default=5000,
        help="Port to bind to (default: 5000).",
    )
    web.add_argument(
        "--debug",
        action="store_true",
        help="Enable debug mode.",
    )
    web.add_argument(
        "--credentials",
        choices=["main", "dev"],
        default="main",
        help="Which credential set to use: 'main' (default) or 'dev'. "
        "Dev uses SPOTIFY_CLIENT_ID_DEV and SPOTIFY_CLIENT_SECRET_DEV.",
    )
    web.add_argument(
        "--env-file",
        type=str,
        help="Path to a specific .env file to load (e.g., .env.dev). "
        "Overrides default .env file.",
    )
    web.set_defaults(func=_cmd_web)

    api = subparsers.add_parser(
        "api",
        help="Start the FastAPI backend server.",
    )
    api.add_argument(
        "--host",
        type=str,
        default="127.0.0.1",
        help="Host to bind to (default: 127.0.0.1).",
    )
    api.add_argument(
        "--port",
        type=int,
        default=8000,
        help="Port to bind to (default: 8000).",
    )
    api.add_argument(
        "--reload",
        action="store_true",
        help="Enable auto-reload for development.",
    )
    api.add_argument(
        "--credentials",
        choices=["main", "dev"],
        default="main",
        help="Which credential set to use: 'main' (default) or 'dev'.",
    )
    api.add_argument(
        "--env-file",
        type=str,
        help="Path to a specific .env file to load (e.g., .env.dev).",
    )
    api.set_defaults(func=_cmd_api)

    find_collab = subparsers.add_parser(
        "find-collab",
        help="Find collaboration tracks between two artists.",
    )
    find_collab.add_argument("artist_a", help="First artist name (Artist A).")
    find_collab.add_argument("artist_b", help="Second artist name (Artist B).")
    find_collab.add_argument(
        "--include-groups",
        type=str,
        default="album,single,appears_on,compilation",
        help="Album types to include (default: 'album,single,appears_on,compilation').",
    )
    find_collab.add_argument(
        "--max-tracks",
        type=int,
        default=100,
        help="Maximum number of tracks to fetch for Artist A (default: 100).",
    )
    find_collab.add_argument(
        "--market",
        type=str,
        default="US",
        help="Market code for track availability (default: 'US').",
    )
    find_collab.add_argument(
        "--refresh-cache",
        action="store_true",
        help="Bypass cache and fetch fresh data from Spotify.",
    )
    find_collab.add_argument(
        "--credentials",
        choices=["main", "dev"],
        default="main",
        help="Which credential set to use: 'main' (default) or 'dev'. "
        "Dev uses SPOTIFY_CLIENT_ID_DEV and SPOTIFY_CLIENT_SECRET_DEV.",
    )
    find_collab.add_argument(
        "--env-file",
        type=str,
        help="Path to a specific .env file to load (e.g., .env.dev). "
        "Overrides default .env file.",
    )
    find_collab.set_defaults(func=_cmd_find_collab)

    edge = subparsers.add_parser(
        "edge",
        help="Debug command to check if an edge exists between two artists (uses same code path as compute).",
    )
    edge.add_argument("artist_a", help="First artist name (Artist A).")
    edge.add_argument("artist_b", help="Second artist name (Artist B).")
    edge.add_argument(
        "--include-groups",
        type=str,
        default="album,single,appears_on,compilation",
        help="Album types to include (default: 'album,single,appears_on,compilation').",
    )
    edge.add_argument(
        "--max-tracks",
        type=int,
        default=100,
        help="Maximum number of tracks to fetch for Artist A (default: 100).",
    )
    edge.add_argument(
        "--market",
        type=str,
        default="US",
        help="Market code for track availability (default: 'US').",
    )
    edge.add_argument(
        "--refresh-cache",
        action="store_true",
        help="Bypass cache and fetch fresh data from Spotify.",
    )
    edge.add_argument(
        "--credentials",
        choices=["main", "dev"],
        default="main",
        help="Which credential set to use: 'main' (default) or 'dev'. "
        "Dev uses SPOTIFY_CLIENT_ID_DEV and SPOTIFY_CLIENT_SECRET_DEV.",
    )
    edge.add_argument(
        "--env-file",
        type=str,
        help="Path to a specific .env file to load (e.g., .env.dev). "
        "Overrides default .env file.",
    )
    edge.set_defaults(func=_cmd_edge)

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


