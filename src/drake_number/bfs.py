import time
from typing import Callable, Dict, List, Optional, Tuple

from .provider import get_artist, get_artist_neighbors
from .spotify_client import (
    SpotifyFetchFailed,
    SpotifyRateLimited,
    _normalize_include_groups,
)


# The most we read for one artist: features on other people's releases included.
FULL_TRACKS = 400
FULL_GROUPS = _normalize_include_groups("album,single,appears_on,compilation")


def shortest_path(
    source_artist_id: str,
    target_artist_id: str,
    max_depth: int = 6,
    max_nodes: int = 20000,
    max_tracks: int = 100,
    include_groups: str = "album,single,appears_on,compilation",
    market: str = "US",
    get_neighbors_fn: Optional[Callable[[str], Dict[str, Dict[str, str]]]] = None,
    full_ends: bool = False,
    deadline: Optional[float] = None,
) -> Tuple[Optional[List[Dict[str, str]]], Dict[str, int]]:
    """
    Find shortest path from source_artist_id to target_artist_id using bidirectional BFS.

    Expands nodes on-the-fly by fetching tracks and building neighbors.
    Level-synchronous: expands a whole level of the smaller frontier per round,
    then picks the meeting point with the smallest total distance, so the
    result is a true shortest path over the neighbors it fetched.
    Respects max_depth (total path length) and max_nodes limits.

    Args:
        get_neighbors_fn: Optional function to get neighbors (for testing).
            If None, uses get_artist_neighbors from spotify_client.
        full_ends: Read the two chosen artists as fully as we can, whatever
            max_tracks and include_groups say. It costs two artists' worth of
            requests and means a route of one or two songs isn't missed.
        deadline: time.monotonic() value after which no more artists are read.

    Returns a tuple of:
    - path: list of dicts or None if no path found
    - stats: dict with "nodes_visited" count
    """
    if source_artist_id == target_artist_id:
        source_info = get_artist(source_artist_id)
        path = [
            {
                "artist_name": source_info.get("name", source_artist_id),
                "via_track_name": "",
                "next_artist_name": source_info.get("name", source_artist_id),
            }
        ]
        return path, {"nodes_visited": 1}

    # Use provided function or default to get_artist_neighbors
    def _get_neighbors(artist_id: str) -> Dict[str, Dict[str, str]]:
        if get_neighbors_fn is not None:
            return get_neighbors_fn(artist_id)
        else:
            full = full_ends and artist_id in (source_artist_id, target_artist_id)
            return get_artist_neighbors(
                artist_id,
                max_tracks=FULL_TRACKS if full else max_tracks,
                include_groups=FULL_GROUPS if full else include_groups,
                market=market,
                refresh_cache=False,  # BFS doesn't bypass cache
            )

    # Cache artist names to avoid repeated API calls
    artist_name_cache: Dict[str, str] = {}  # artist_id -> name
    artist_id_cache: Dict[str, str] = {}  # name -> artist_id (for reverse lookup)
    
    def get_artist_name(artist_id: str) -> str:
        if artist_id not in artist_name_cache:
            try:
                info = get_artist(artist_id)
                name = info.get("name") if isinstance(info, dict) else None
                if name:
                    artist_name_cache[artist_id] = name
                    artist_id_cache[name] = artist_id  # Store reverse mapping
                else:
                    # Fallback to ID if name not found
                    artist_name_cache[artist_id] = artist_id
                    artist_id_cache[artist_id] = artist_id
            except (SpotifyFetchFailed, SpotifyRateLimited):
                # Re-raise these - they should be handled at CLI level
                raise
            except Exception:
                # For other errors, fallback to ID
                artist_name_cache[artist_id] = artist_id
                artist_id_cache[artist_id] = artist_id
        return artist_name_cache[artist_id]
    
    def get_artist_id_from_name(name: str) -> Optional[str]:
        """Get artist ID from name using cache."""
        return artist_id_cache.get(name)

    # Level-synchronous bidirectional BFS.
    #
    # Each side keeps a parent map (for path reconstruction) and a distance map.
    # On every round we expand ONE WHOLE LEVEL of the smaller frontier, and only
    # after the level is finished do we pick the meeting point with the
    # smallest total distance. Stopping at the first meeting while expanding
    # node-by-node (the old approach) can return a longer path than necessary;
    # finishing the level is what makes the result a true shortest path.
    parents: Tuple[Dict[str, Tuple[str, str, str]], Dict[str, Tuple[str, str, str]]] = (
        {source_artist_id: (source_artist_id, "", "")},  # forward: artist -> (prev, track_id, track_name)
        {target_artist_id: (target_artist_id, "", "")},  # backward
    )
    dist: Tuple[Dict[str, int], Dict[str, int]] = (
        {source_artist_id: 0},
        {target_artist_id: 0},
    )
    frontiers: List[List[str]] = [[source_artist_id], [target_artist_id]]
    depths = [0, 0]
    nodes_expanded = 0
    fetch_error: Optional[Exception] = None
    best_meeting: Optional[str] = None
    best_length = float("inf")

    def _out_of_budget() -> bool:
        return nodes_expanded >= max_nodes or (deadline is not None and time.monotonic() >= deadline)

    def _stats() -> Dict[str, int]:
        return {
            "nodes_visited": len(parents[0]) + len(parents[1]),
            "nodes_expanded": nodes_expanded,
        }

    while frontiers[0] and frontiers[1]:
        # Every path found by the next expansion has length depths[0] + depths[1] + 1.
        if depths[0] + depths[1] + 1 > max_depth:
            break

        side = 0 if len(frontiers[0]) <= len(frontiers[1]) else 1
        other = 1 - side
        visited, other_visited = parents[side], parents[other]
        next_frontier: List[str] = []

        for current_id in frontiers[side]:
            if _out_of_budget():
                break
            try:
                neighbors = _get_neighbors(current_id)
            except SpotifyRateLimited:
                raise  # long wait required: abort the whole search
            except SpotifyFetchFailed as exc:
                # Unknown, not "no collaborators": remember it and keep going.
                fetch_error = exc
                nodes_expanded += 1
                continue
            except Exception:
                nodes_expanded += 1  # skip bad data, but count it toward the budget
                continue
            nodes_expanded += 1

            for neighbor_id, edge_info in (neighbors or {}).items():
                if neighbor_id in visited:
                    continue
                visited[neighbor_id] = (
                    current_id,
                    edge_info.get("track_id", ""),
                    edge_info.get("track_name", ""),
                )
                dist[side][neighbor_id] = depths[side] + 1
                next_frontier.append(neighbor_id)
                if neighbor_id in other_visited:
                    length = depths[side] + 1 + dist[other][neighbor_id]
                    if length < best_length:
                        best_meeting, best_length = neighbor_id, length

        frontiers[side] = next_frontier
        depths[side] += 1

        if best_meeting is not None or _out_of_budget():
            break

    if best_meeting is None or best_length > max_depth:
        if fetch_error is not None:
            raise fetch_error  # we couldn't see the whole neighborhood
        return None, _stats()

    path_forward = _reconstruct_path(best_meeting, parents[0], parents[1], get_artist_name)
    if path_forward:
        # Refinement re-checks consecutive hops with the most permissive fetch
        # settings. The search itself is exact for the neighbors it was given;
        # refinement only helps when wider settings reveal extra collaborations.
        from .path_refinement import refine_path
        try:
            refined_path = refine_path(
                path_forward,
                source_artist_id,
                target_artist_id,
                max_tracks=400,
                include_groups="album,single,appears_on,compilation",
                market=market,
                get_artist_id_fn=lambda name: get_artist_id_from_name(name),
            )
            if len(refined_path) < len(path_forward):
                path_forward = refined_path
        except Exception as e:
            import sys
            print(f"Warning: Path refinement failed: {e}", file=sys.stderr)
    return path_forward, _stats()


def _reconstruct_path(
    meeting_point: str,
    visited_forward: Dict[str, Tuple[str, str, str]],
    visited_backward: Dict[str, Tuple[str, str, str]],
    get_artist_name: Callable[[str], str],
) -> List[Dict[str, str]]:
    """
    Reconstruct the full path from source to target given the meeting point.

    Args:
        meeting_point: The artist_id where the two frontiers met
        visited_forward: Parent map from forward BFS {artist_id: (prev, track_id, track_name)}
        visited_backward: Parent map from backward BFS {artist_id: (prev, track_id, track_name)}
        get_artist_name: Function to get artist name from ID

    Returns:
        List of path steps with artist names and track names
    """
    # Build path from source to meeting point
    path_forward: List[Tuple[str, str, str, str]] = []  # (artist_id, track_id, track_name, next_artist_id)
    current = meeting_point
    
    while current in visited_forward:
        prev, track_id, track_name = visited_forward[current]
        if prev == current:  # Reached source
            break
        path_forward.insert(0, (prev, track_id, track_name, current))
        current = prev

    # Build path from meeting point to target
    path_backward: List[Tuple[str, str, str, str]] = []
    current = meeting_point
    
    while current in visited_backward:
        prev, track_id, track_name = visited_backward[current]
        if prev == current:  # Reached target
            break
        # For backward path, we need to reverse the direction
        path_backward.append((current, track_id, track_name, prev))
        current = prev

    # Combine paths
    full_path = path_forward + path_backward

    # Convert to result format with names
    result: List[Dict[str, str]] = []
    for aid, track_id, via_track, next_aid in full_path:
        result.append(
            {
                "artist_name": get_artist_name(aid),
                "via_track_name": via_track,
                "next_artist_name": get_artist_name(next_aid),
                "track_id": track_id,
            }
        )

    return result



