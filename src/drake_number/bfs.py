from collections import deque
from typing import Dict, List, Optional, Tuple

from .spotify_client import get_artist, get_artist_neighbors, SpotifyFetchFailed


def shortest_path(
    source_artist_id: str,
    target_artist_id: str,
    max_depth: int = 6,
    max_nodes: int = 20000,
    max_tracks: int = 100,
    include_groups: str = "album,single,appears_on,compilation",
) -> Tuple[Optional[List[Dict[str, str]]], Dict[str, int]]:
    """
    Find shortest path from source_artist_id to target_artist_id using BFS.

    Expands nodes on-the-fly by fetching tracks and building neighbors.
    Respects max_depth and max_nodes limits.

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

    # Cache artist names to avoid repeated API calls
    artist_name_cache: Dict[str, str] = {}

    def get_artist_name(artist_id: str) -> str:
        if artist_id not in artist_name_cache:
            try:
                info = get_artist(artist_id)
                artist_name_cache[artist_id] = info.get("name", artist_id)
            except Exception:
                artist_name_cache[artist_id] = artist_id
        return artist_name_cache[artist_id]

    # BFS: queue holds (artist_id, depth, path_so_far)
    # path_so_far is list of (artist_id, via_track_name, next_artist_id)
    queue: deque[Tuple[str, int, List[Tuple[str, str, str]]]] = deque()
    visited: set[str] = set()
    nodes_expanded = 0

    queue.append((source_artist_id, 0, []))
    visited.add(source_artist_id)

    while queue:
        current_id, depth, path_so_far = queue.popleft()

        if depth >= max_depth:
            continue

        if nodes_expanded >= max_nodes:
            break

        # Expand current node: get neighbors on-the-fly
        try:
            neighbors = get_artist_neighbors(
                current_id, max_tracks=max_tracks, include_groups=include_groups
            )
        except SpotifyFetchFailed:
            # Re-raise Spotify fetch failures - they should be handled at CLI level
            raise
        except Exception:
            # Skip other errors (e.g., missing data)
            continue

        nodes_expanded += 1

        for neighbor_id, edge_info in neighbors.items():
            if neighbor_id in visited:
                continue

            visited.add(neighbor_id)
            track_name = edge_info.get("track_name", "")

            new_path = path_so_far + [
                (current_id, track_name, neighbor_id)
            ]

            if neighbor_id == target_artist_id:
                # Reconstruct full path with names
                result: List[Dict[str, str]] = []
                for aid, via_track, next_aid in new_path:
                    result.append(
                        {
                            "artist_name": get_artist_name(aid),
                            "via_track_name": via_track,
                            "next_artist_name": get_artist_name(next_aid),
                        }
                    )
                stats = {"nodes_visited": len(visited)}
                return result, stats

            if depth + 1 < max_depth:
                queue.append((neighbor_id, depth + 1, new_path))

    stats = {"nodes_visited": len(visited)}
    return None, stats

