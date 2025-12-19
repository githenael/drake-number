from collections import deque
from typing import Callable, Dict, List, Optional, Tuple

from .provider import get_artist, get_artist_neighbors
from .spotify_client import (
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
                    # Refine the path to find any shortcuts
                    # Use most permissive parameters for refinement to catch all possible shortcuts
                    # (even if the path was found with restrictive parameters)
                    from .path_refinement import refine_path
                    try:
                        refined_path = refine_path(
                            path_forward,
                            source_artist_id,
                            target_artist_id,
                            max_tracks=400,  # Use Phase 3 max_tracks for refinement
                            include_groups="album,single,appears_on,compilation",  # Use Phase 3 include_groups
                            market=market,
                            get_artist_id_fn=lambda name: get_artist_id_from_name(name),
                        )
                        # Only use refined path if it's actually shorter
                        if len(refined_path) < len(path_forward):
                            path_forward = refined_path
                    except Exception as e:
                        # If refinement fails, use original path
                        # Log the error for debugging (but don't fail the whole search)
                        import sys
                        print(f"Warning: Path refinement failed: {e}", file=sys.stderr)
                        pass
                    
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



