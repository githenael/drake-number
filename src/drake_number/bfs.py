from collections import deque
from typing import Callable, Dict, List, Optional, Tuple

from .spotify_client import (
    get_artist,
    get_artist_neighbors,
    SpotifyFetchFailed,
    SpotifyRateLimited,
)


def shortest_path(
    source_artist_id: str,
    target_artist_id: str,
    max_depth: int = 6,
    max_nodes: int = 20000,
    max_tracks: int = 100,
    include_groups: str = "album,single,appears_on,compilation",
    market: str = "US",
    get_neighbors_fn: Optional[Callable[[str], Dict[str, Dict[str, str]]]] = None,
) -> Tuple[Optional[List[Dict[str, str]]], Dict[str, int]]:
    """
    Find shortest path from source_artist_id to target_artist_id using bidirectional BFS.

    Expands nodes on-the-fly by fetching tracks and building neighbors.
    Expands the smaller frontier each iteration for efficiency.
    Respects max_depth (total path length) and max_nodes limits.

    Args:
        get_neighbors_fn: Optional function to get neighbors (for testing).
            If None, uses get_artist_neighbors from spotify_client.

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
            return get_artist_neighbors(
                artist_id,
                max_tracks=max_tracks,
                include_groups=include_groups,
                market=market,
                refresh_cache=False,  # BFS doesn't bypass cache
            )

    # Cache artist names to avoid repeated API calls
    artist_name_cache: Dict[str, str] = {}

    def get_artist_name(artist_id: str) -> str:
        if artist_id not in artist_name_cache:
            try:
                info = get_artist(artist_id)
                name = info.get("name") if isinstance(info, dict) else None
                if name:
                    artist_name_cache[artist_id] = name
                else:
                    # Fallback to ID if name not found
                    artist_name_cache[artist_id] = artist_id
            except (SpotifyFetchFailed, SpotifyRateLimited):
                # Re-raise these - they should be handled at CLI level
                raise
            except Exception:
                # For other errors, fallback to ID
                artist_name_cache[artist_id] = artist_id
        return artist_name_cache[artist_id]

    # Bidirectional BFS: maintain two queues and parent maps
    # Parent map stores: {artist_id: (prev_artist_id, via_track_id, via_track_name)}
    queue_forward: deque[Tuple[str, int]] = deque()  # (artist_id, depth)
    queue_backward: deque[Tuple[str, int]] = deque()  # (artist_id, depth)
    
    visited_forward: Dict[str, Tuple[str, str, str]] = {}  # artist_id -> (prev, track_id, track_name)
    visited_backward: Dict[str, Tuple[str, str, str]] = {}  # artist_id -> (prev, track_id, track_name)
    
    nodes_expanded = 0

    # Initialize both frontiers
    queue_forward.append((source_artist_id, 0))
    visited_forward[source_artist_id] = (source_artist_id, "", "")  # self-loop for source
    
    queue_backward.append((target_artist_id, 0))
    visited_backward[target_artist_id] = (target_artist_id, "", "")  # self-loop for target

    # Check for direct connection before starting BFS
    # If source and target are directly connected, we can find it immediately
    # Check both directions since the connection might be found from either side
    try:
        source_neighbors = _get_neighbors(source_artist_id)
        if target_artist_id in source_neighbors:
            # Direct connection found from source's side!
            edge_info = source_neighbors[target_artist_id]
            track_name = edge_info.get("track_name", "")
            path = [
                {
                    "artist_name": get_artist_name(source_artist_id),
                    "via_track_name": track_name,
                    "next_artist_name": get_artist_name(target_artist_id),
                }
            ]
            stats = {"nodes_visited": 2}  # Source and target
            return path, stats
    except (SpotifyRateLimited, SpotifyFetchFailed):
        # If we can't fetch neighbors, continue with BFS
        pass
    except Exception:
        # For other errors, try checking target's neighbors
        pass
    
    # Also check target's neighbors (in case the connection is only found from target's side)
    try:
        target_neighbors = _get_neighbors(target_artist_id)
        if source_artist_id in target_neighbors:
            # Direct connection found from target's side!
            edge_info = target_neighbors[source_artist_id]
            track_name = edge_info.get("track_name", "")
            path = [
                {
                    "artist_name": get_artist_name(source_artist_id),
                    "via_track_name": track_name,
                    "next_artist_name": get_artist_name(target_artist_id),
                }
            ]
            stats = {"nodes_visited": 2}  # Source and target
            return path, stats
    except (SpotifyRateLimited, SpotifyFetchFailed):
        # If we can't fetch neighbors, continue with BFS
        pass
    except Exception:
        # For other errors, continue with BFS
        pass

    while queue_forward or queue_backward:
        # Check node limit
        if nodes_expanded >= max_nodes:
            break

        # Expand the smaller frontier
        expand_forward = (
            len(queue_forward) <= len(queue_backward) and len(queue_forward) > 0
        ) or len(queue_backward) == 0

        if expand_forward:
            if not queue_forward:
                continue
            current_id, depth = queue_forward.popleft()
            visited_map = visited_forward
            other_visited_map = visited_backward
            queue = queue_forward
        else:
            if not queue_backward:
                continue
            current_id, depth = queue_backward.popleft()
            visited_map = visited_backward
            other_visited_map = visited_forward
            queue = queue_backward

        # Check depth limit (max_depth is total path length)
        # For bidirectional BFS, each side can go up to max_depth // 2 (rounded up)
        # This ensures total path length doesn't exceed max_depth
        # Special case: if max_depth=1, we only want direct connections (already checked above)
        # So we shouldn't expand neighbors in that case
        if max_depth == 1:
            # Already checked for direct connection above, so no need to expand
            continue
        max_side_depth = (max_depth + 1) // 2
        if depth >= max_side_depth:
            continue

        # Expand current node: get neighbors on-the-fly
        try:
            neighbors = _get_neighbors(current_id)
        except SpotifyRateLimited:
            # Rate limit with long wait time - abort immediately
            raise
        except SpotifyFetchFailed:
            # For bidirectional BFS, if one side fails, try to continue with the other side
            # Only abort if both sides have failed or we've exhausted retries
            # Mark this node as failed and continue with the other frontier
            nodes_expanded += 1
            # Try to continue with the other frontier if available
            if expand_forward and queue_backward:
                continue  # Try backward frontier
            elif not expand_forward and queue_forward:
                continue  # Try forward frontier
            else:
                # Both frontiers exhausted or failed, re-raise
                raise
        except Exception:
            # Skip other errors (e.g., missing data)
            # But still increment nodes_expanded to avoid infinite loops
            nodes_expanded += 1
            continue

        nodes_expanded += 1

        # If no neighbors found, continue to next node
        if not neighbors:
            continue

        for neighbor_id, edge_info in neighbors.items():
            if neighbor_id in visited_map:
                continue

            # Add to visited map with parent info
            track_id = edge_info.get("track_id", "")
            track_name = edge_info.get("track_name", "")
            visited_map[neighbor_id] = (current_id, track_id, track_name)

            # Check if we've found a connection
            if neighbor_id in other_visited_map:
                # Found intersection! Reconstruct path
                path_forward = _reconstruct_path(
                    neighbor_id, visited_forward, visited_backward, get_artist_name
                )
                if path_forward:
                    stats = {"nodes_visited": len(visited_forward) + len(visited_backward)}
                    return path_forward, stats

            # Add to queue for next expansion
            if depth + 1 <= max_side_depth:
                queue.append((neighbor_id, depth + 1))

    stats = {"nodes_visited": len(visited_forward) + len(visited_backward)}
    return None, stats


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
    path_forward: List[Tuple[str, str, str]] = []  # (artist_id, track_name, next_artist_id)
    current = meeting_point
    
    while current in visited_forward:
        prev, track_id, track_name = visited_forward[current]
        if prev == current:  # Reached source
            break
        path_forward.insert(0, (prev, track_name, current))
        current = prev

    # Build path from meeting point to target
    path_backward: List[Tuple[str, str, str]] = []
    current = meeting_point
    
    while current in visited_backward:
        prev, track_id, track_name = visited_backward[current]
        if prev == current:  # Reached target
            break
        # For backward path, we need to reverse the direction
        path_backward.append((current, track_name, prev))
        current = prev

    # Combine paths
    full_path = path_forward + path_backward

    # Convert to result format with names
    result: List[Dict[str, str]] = []
    for aid, via_track, next_aid in full_path:
        result.append(
            {
                "artist_name": get_artist_name(aid),
                "via_track_name": via_track,
                "next_artist_name": get_artist_name(next_aid),
            }
        )

    return result

