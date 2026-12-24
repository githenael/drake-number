"""Path refinement to find shortest paths by detecting direct collaborations."""
from typing import Dict, List, Optional, Callable, Tuple, Any

from .provider import get_artist_neighbors, get_artist, search_artist
from .spotify_client import SpotifyFetchFailed, SpotifyRateLimited


def refine_path(
    path: List[Dict[str, str]],
    source_id: str,
    target_id: str,
    max_tracks: int = 50,
    include_groups: str = "album,single,appears_on,compilation",
    market: str = "US",
    get_artist_id_fn: Optional[Callable[[str], str]] = None,
) -> List[Dict[str, str]]:
    """
    Refine a path by checking for direct collaborations between non-adjacent artists.
    
    This function checks if any two artists in the path (that are not directly adjacent)
    have a direct collaboration. If found, it replaces the intermediate steps with
    the direct connection, shortening the path.
    
    Args:
        path: List of path steps, each with "artist_name", "next_artist_name", etc.
        source_id: Source artist ID
        target_id: Target artist ID
        max_tracks: Maximum tracks to check per artist
        include_groups: Album types to include
        market: Market code
        get_artist_id_fn: Optional function to get artist ID from name (for caching)
    
    Returns:
        Refined (potentially shorter) path
    """
    if not path or len(path) <= 1:
        return path
    
    # Build a map of artist names to IDs
    # We'll need IDs to check for collaborations
    name_to_id: Dict[str, str] = {}
    name_to_id[path[0]["artist_name"]] = source_id
    
    # Get target name from last step
    target_name = path[-1]["next_artist_name"]
    name_to_id[target_name] = target_id
    
    # Helper to get artist ID from name
    def get_id_from_name(name: str) -> Optional[str]:
        if name in name_to_id:
            return name_to_id[name]
        
        # Try to look it up using provided function
        if get_artist_id_fn:
            artist_id = get_artist_id_fn(name)
            if artist_id:
                name_to_id[name] = artist_id
                return artist_id
        
        # Fallback: search for artist by name
        try:
            results = search_artist(name, limit=1, refresh_cache=False)
            if results and len(results) > 0:
                artist_id = results[0].get("id")
                if artist_id:
                    name_to_id[name] = artist_id
                    return artist_id
        except Exception:
            pass
        
        return None
    
    # Build list of all artist IDs in the path
    # Path format: [{"artist_name": "A", "next_artist_name": "B"}, ...]
    artist_ids: List[Optional[str]] = [source_id]
    for step in path:
        next_name = step.get("next_artist_name")
        if next_name:
            artist_id = get_id_from_name(next_name)
            artist_ids.append(artist_id)
        else:
            artist_ids.append(None)
    
    # Cache for neighbor lookups to avoid redundant API calls
    neighbor_cache: Dict[str, Dict[str, Dict[str, Any]]] = {}
    
    def get_cached_neighbors(artist_id: str) -> Dict[str, Dict[str, Any]]:
        """Get neighbors for an artist, using cache."""
        if artist_id in neighbor_cache:
            return neighbor_cache[artist_id]
        
        try:
            # For refinement, we want to use the most permissive parameters
            # The cache key includes parameters, so this will use Phase 3 cache if available,
            # or compute fresh with Phase 3 parameters if not cached
            neighbors = get_artist_neighbors(
                artist_id,
                max_tracks=max_tracks,
                include_groups=include_groups,
                market=market,
                refresh_cache=False,  # Use cache, but cache key includes params so Phase 3 params = Phase 3 cache
            )
            neighbor_cache[artist_id] = neighbors
            return neighbors
        except (SpotifyFetchFailed, SpotifyRateLimited):
            # If we can't fetch, return empty dict (skip refinement for this artist)
            neighbor_cache[artist_id] = {}
            return {}
        except Exception as e:
            # Log other exceptions but don't fail refinement
            # Return empty dict to skip this artist
            neighbor_cache[artist_id] = {}
            return {}
    
    # Try to find shortcuts: check all pairs (i, j) where j > i+1
    # If artist[i] and artist[j] have a direct collaboration, we can skip the intermediate steps
    refined_path: List[Dict[str, str]] = []
    i = 0
    shortcuts_found = 0
    
    while i < len(artist_ids) - 1:
        current_id = artist_ids[i]
        if current_id is None:
            # Can't refine, just add the step
            if i < len(path):
                refined_path.append(path[i])
            i += 1
            continue
        
        # Check neighbors of current artist
        neighbors = get_cached_neighbors(current_id)
        
        # Look ahead to find the furthest artist we can reach directly
        best_j = i + 1
        best_edge = None
        
        for j in range(i + 2, len(artist_ids)):
            target_artist_id = artist_ids[j]
            if target_artist_id is None:
                continue
            
            # Check if current artist has a direct collaboration with target
            if target_artist_id in neighbors:
                # Found a direct connection!
                import sys
                current_name = path[i].get("artist_name", "?") if i < len(path) else "?"
                target_name = path[j-1].get("next_artist_name", "?") if j > 0 and j-1 < len(path) else "?"
                print(f"[Path Refinement] ✓ Found shortcut: {current_name} (pos {i}) -> {target_name} (pos {j}), skipping {j - i - 1} steps via '{neighbors[target_artist_id].get('track_name', '?')}'", file=sys.stderr)
                best_j = j
                best_edge = neighbors[target_artist_id]
        
        # If we found a shortcut, use it
        if best_j > i + 1 and best_edge:
            shortcuts_found += 1
            # Add direct connection
            current_name = path[i]["artist_name"] if i < len(path) else get_artist_name(current_id)
            target_name = path[best_j - 1]["next_artist_name"] if best_j - 1 < len(path) else get_artist_name(artist_ids[best_j])
            
            refined_path.append({
                "artist_name": current_name,
                "next_artist_name": target_name,
                "track_id": best_edge.get("track_id", ""),
                "via_track_name": best_edge.get("track_name", ""),
            })
            i = best_j
        else:
            # No shortcut found, add the next step
            if i < len(path):
                refined_path.append(path[i])
            i += 1
    
    # Ensure we have the target in the last step
    if refined_path and len(refined_path) > 0:
        last_step = refined_path[-1]
        if last_step.get("next_artist_name") != target_name:
            # Make sure target is included
            pass  # Already handled by the loop
    
    # Debug: Log if refinement found shortcuts
    if shortcuts_found > 0:
        import sys
        print(f"[Path Refinement] Found {shortcuts_found} shortcut(s), reduced path from {len(path)} to {len(refined_path)} steps", file=sys.stderr)
    
    # Recursively refine if we found shortcuts (to catch nested shortcuts)
    # Limit recursion depth to prevent infinite loops
    if shortcuts_found > 0 and len(refined_path) < len(path) and len(refined_path) > 1:
        # Recursively refine the refined path to catch any nested shortcuts
        # Pass a flag to prevent infinite recursion (we'll only do one level of recursion)
        further_refined = refine_path(
            refined_path,
            source_id,
            target_id,
            max_tracks=max_tracks,
            include_groups=include_groups,
            market=market,
            get_artist_id_fn=get_artist_id_fn,
        )
        # Only use further refined if it's shorter
        if len(further_refined) < len(refined_path):
            return further_refined
    
    return refined_path if refined_path else path


def get_artist_name(artist_id: str) -> str:
    """Helper to get artist name from ID."""
    try:
        artist_info = get_artist(artist_id)
        return artist_info.get("name", artist_id) if isinstance(artist_info, dict) else artist_id
    except Exception:
        return artist_id


def refine_path_subpaths(
    path: List[Dict[str, str]],
    source_id: str,
    target_id: str,
    max_depth: int = 6,
    max_nodes: int = 20000,
    max_tracks: int = 400,
    include_groups: str = "album,single,appears_on,compilation",
    market: str = "US",
    time_budget_seconds: float = 8.0,
    max_intermediate_nodes: int = 10,
    max_pair_checks: int = 30,
) -> Tuple[List[Dict[str, str]], Optional[str]]:
    """
    Refine a path by replacing subpaths with shorter alternatives.
    
    For each intermediate node v in the path:
    - Compute shortest path source -> v and v -> target
    - If len(source->v) + len(v->target) < len(current_path), use the stitched path
    
    Also considers pairs of intermediate nodes (vi, vj) for subpath replacement.
    
    Args:
        path: List of path steps, each with "artist_name", "next_artist_name", etc.
        source_id: Source artist ID
        target_id: Target artist ID
        max_depth: Maximum depth for BFS searches
        max_nodes: Maximum nodes to explore per BFS search
        max_tracks: Maximum tracks per artist for neighbor computation
        include_groups: Album types to include
        market: Market code
        time_budget_seconds: Maximum time to spend on refinement (default 8 seconds)
        max_intermediate_nodes: Maximum number of intermediate nodes to check (default 10)
        max_pair_checks: Maximum number of node pairs to check (default 30)
    
    Returns:
        Tuple of (refined_path, improvement_description)
        improvement_description is None if no improvement found, otherwise describes the improvement
    """
    if not path or len(path) <= 2:
        # Path too short to refine
        return path, None
    
    import time
    from .bfs import shortest_path
    
    start_time = time.time()
    deadline = time.monotonic() + time_budget_seconds  # also stops a search that's underway
    
    # Extract intermediate artist IDs from path (exclude source and target)
    # Path format: [{"artist_name": "A", "next_artist_name": "B"}, ...]
    intermediate_ids: List[str] = []
    name_to_id: Dict[str, str] = {}
    name_to_id[path[0]["artist_name"]] = source_id
    # Add target name to ID mapping if available
    if path and len(path) > 0:
        target_name = path[-1].get("next_artist_name")
        if target_name:
            name_to_id[target_name] = target_id
    
    # Helper to get artist ID from name
    def get_id_from_name(name: str) -> Optional[str]:
        if name in name_to_id:
            return name_to_id[name]
        try:
            results = search_artist(name, limit=1, refresh_cache=False)
            if results and len(results) > 0:
                artist_id = results[0].get("id")
                if artist_id:
                    name_to_id[name] = artist_id
                    return artist_id
        except Exception:
            pass
        return None
    
    # Extract all intermediate artist IDs (skip source and target)
    for step in path[:-1]:  # Exclude last step (target)
        next_name = step.get("next_artist_name")
        if next_name:
            artist_id = get_id_from_name(next_name)
            if artist_id and artist_id != source_id and artist_id != target_id:
                intermediate_ids.append(artist_id)
    
    # Limit intermediate nodes to check
    intermediate_ids = intermediate_ids[:max_intermediate_nodes]
    
    if not intermediate_ids:
        return path, None
    
    # In-memory cache for subpath results: (u, v) -> (path, length)
    path_cache: Dict[Tuple[str, str], Tuple[Optional[List[Dict[str, str]]], int]] = {}
    
    def get_cached_path(u_id: str, v_id: str) -> Tuple[Optional[List[Dict[str, str]]], int]:
        """Get cached path or compute and cache it."""
        cache_key = (u_id, v_id)
        if cache_key in path_cache:
            return path_cache[cache_key]
        
        # Check time budget
        if time.time() - start_time > time_budget_seconds:
            # Out of time, return None to indicate no path found
            path_cache[cache_key] = (None, float('inf'))
            return None, float('inf')
        
        try:
            subpath, _ = shortest_path(
                source_artist_id=u_id,
                target_artist_id=v_id,
                max_depth=max_depth,
                max_nodes=max_nodes,
                max_tracks=max_tracks,
                include_groups=include_groups,
                market=market,
                deadline=deadline,
            )
            path_length = len(subpath) if subpath else float('inf')
            path_cache[cache_key] = (subpath, path_length)
            return subpath, path_length
        except Exception:
            # If path search fails, cache as no path
            path_cache[cache_key] = (None, float('inf'))
            return None, float('inf')
    
    # Try single intermediate node refinement: source -> v -> target
    best_path = path
    best_length = len(path)
    improvement_desc = None
    
    for v_id in intermediate_ids:
        # Check time budget
        if time.time() - start_time > time_budget_seconds:
            break
        
        # Get paths: source -> v and v -> target
        path_to_v, len_to_v = get_cached_path(source_id, v_id)
        path_from_v, len_from_v = get_cached_path(v_id, target_id)
        
        if path_to_v and path_from_v:
            # Stitch paths together
            # path_to_v ends with a step where next_artist_name is v
            # path_from_v starts with a step where artist_name is v
            # They connect correctly, so just concatenate
            stitched = path_to_v + path_from_v
            stitched_length = len(stitched)
            
            if stitched_length < best_length:
                best_path = stitched
                best_length = stitched_length
                # Get artist name for description
                try:
                    v_name = get_artist_name(v_id)
                    improvement_desc = f"via anchor {v_name}"
                except Exception:
                    improvement_desc = f"via intermediate node"
    
    # Try pair refinement: check pairs (vi, vj) for subpath replacement
    # Limit number of pairs to check
    pair_checks = 0
    for i, vi_id in enumerate(intermediate_ids):
        if pair_checks >= max_pair_checks:
            break
        if time.time() - start_time > time_budget_seconds:
            break
        
        for j, vj_id in enumerate(intermediate_ids[i+1:], start=i+1):
            if pair_checks >= max_pair_checks:
                break
            if time.time() - start_time > time_budget_seconds:
                break
            
            pair_checks += 1
            
            # Find positions of vi and vj in the original path
            vi_pos = None
            vj_pos = None
            current_id = source_id
            for pos, step in enumerate(path):
                next_name = step.get("next_artist_name")
                if next_name:
                    next_id = get_id_from_name(next_name)
                    if next_id == vi_id:
                        vi_pos = pos
                    if next_id == vj_id:
                        vj_pos = pos
                    current_id = next_id
            
            if vi_pos is None or vj_pos is None or vj_pos <= vi_pos:
                continue
            
            # Get subpath vi -> vj
            subpath_vi_vj, len_vi_vj = get_cached_path(vi_id, vj_id)
            
            # Calculate number of steps being replaced: from step vi_pos to step vj_pos (inclusive)
            # This is (vj_pos - vi_pos + 1) steps
            original_segment_length = vj_pos - vi_pos + 1
            
            if subpath_vi_vj and len_vi_vj < original_segment_length:
                # Found shorter subpath! Replace segment vi_pos to vj_pos (inclusive)
                # Build new path: path[0:vi_pos] + subpath_vi_vj + path[vj_pos+1:]
                new_path = path[:vi_pos] + subpath_vi_vj + path[vj_pos+1:]
                new_length = len(new_path)
                
                if new_length < best_length:
                    best_path = new_path
                    best_length = new_length
                    try:
                        vi_name = get_artist_name(vi_id)
                        vj_name = get_artist_name(vj_id)
                        improvement_desc = f"via subpath {vi_name} -> {vj_name}"
                    except Exception:
                        improvement_desc = f"via subpath replacement"
    
    # Only return improved path if it's actually shorter
    if best_length < len(path):
        return best_path, improvement_desc
    
    return path, None

