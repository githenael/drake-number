"""Web interface for drake-number."""
import argparse
import json
import time
from typing import Dict, Optional

from flask import Flask, render_template, request, jsonify

from .cli import (
    _cmd_compute,
    _format_json_output,
    _load_credentials,
    _resolve_target_artist,
    _normalize_include_groups,
)
from .spotify_client import (
    get_artist_neighbors,
    reset_stats,
    get_stats,
    search_artist,
    set_request_delay,
    SpotifyFetchFailed,
    SpotifyRateLimited,
)
from .bfs import shortest_path
from .cli import _compute_widening
from .path_refinement import refine_path_subpaths


import os

# Get the directory where this file is located
_current_dir = os.path.dirname(os.path.abspath(__file__))

app = Flask(
    __name__,
    template_folder=os.path.join(_current_dir, 'templates'),
    static_folder=os.path.join(_current_dir, 'static'),
)


def compute_path_web(
    source_name: str,
    target_name: str = "Drake",
    target_id: Optional[str] = None,
    widen: bool = False,
    max_depth: int = 6,
    max_nodes: int = 20000,
    market: str = "US",
    refresh_cache: bool = False,
    refine: bool = True,
) -> Dict:
    """
    Compute path between two artists (web-friendly version).
    
    Returns a dict suitable for JSON response (not SystemExit).
    """
    start_time = time.time()
    
    try:
        # Resolve source artist
        artists = search_artist(source_name, limit=1, refresh_cache=refresh_cache)
        if not artists:
            return {
                "error": f"No artist found matching {source_name!r}.",
                "source": None,
                "target": None,
                "steps": 0,
                "path": [],
                "stats": {},
            }
        
        source_artist = artists[0]
        source_name_resolved = source_artist.get("name")
        source_id = source_artist.get("id")
        
        if not source_id:
            return {
                "error": "Resolved source artist has no id.",
                "source": None,
                "target": None,
                "steps": 0,
                "path": [],
                "stats": {},
            }
        
        # Resolve target artist
        target_id_resolved, target_name_resolved = _resolve_target_artist(
            target_name=target_name,
            target_id=target_id,
            refresh_cache=refresh_cache,
        )
        
        # Determine search mode
        use_widen = widen
        
        # Fast path: Check if target is a direct neighbor
        try:
            if use_widen:
                include_groups = _normalize_include_groups("album,single")
                max_tracks = 50
            else:
                include_groups = _normalize_include_groups("album,single")
                max_tracks = 50
            
            source_neighbors = get_artist_neighbors(
                source_id,
                max_tracks=max_tracks,
                include_groups=include_groups,
                market=market,
                refresh_cache=refresh_cache,
            )
            
            if target_id_resolved in source_neighbors:
                # Direct connection found!
                edge_info = source_neighbors[target_id_resolved]
                track_name = edge_info.get("track_name", "")
                track_id = edge_info.get("track_id", "")
                
                path = [
                    {
                        "artist_name": source_name_resolved,
                        "via_track_name": track_name,
                        "next_artist_name": target_name_resolved,
                        "track_id": track_id,
                    }
                ]
                
                duration = time.time() - start_time
                reset_stats()
                api_stats = get_stats()
                bfs_stats = {"nodes_visited": 2}
                
                return json.loads(_format_json_output(
                    source_id=source_id,
                    source_name=source_name_resolved,
                    target_id=target_id_resolved,
                    target_name=target_name_resolved,
                    path=path,
                    stats=bfs_stats,
                    api_stats=api_stats,
                    duration=duration,
                    phases=None,
                ))
        except (SpotifyRateLimited, SpotifyFetchFailed):
            # Continue with BFS
            pass
        
        # Reset stats before BFS
        reset_stats()
        
        if use_widen:
            path, phases_info = _compute_widening(
                source_id=source_id,
                target_id=target_id_resolved,
                source_name=source_name_resolved,
                target_name=target_name_resolved,
                max_depth=max_depth,
                max_nodes=max_nodes,
                market=market,
                json_mode=True,  # Suppress output
            )
            duration = time.time() - start_time
            api_stats = get_stats()
            total_nodes = sum(phase.get("nodes_visited", 0) for phase in phases_info) if phases_info else 0
            bfs_stats = {"nodes_visited": total_nodes}
        else:
            include_groups = _normalize_include_groups("album,single")
            max_tracks = 50
            
            path, stats = shortest_path(
                source_artist_id=source_id,
                target_artist_id=target_id_resolved,
                max_depth=max_depth,
                max_nodes=max_nodes,
                max_tracks=max_tracks,
                include_groups=include_groups,
                market=market,
            )
            duration = time.time() - start_time
            api_stats = get_stats()
            bfs_stats = stats
            phases_info = None
            
            if path is None:
                return json.loads(_format_json_output(
                    source_id=source_id,
                    source_name=source_name_resolved,
                    target_id=target_id_resolved,
                    target_name=target_name_resolved,
                    path=None,
                    stats=bfs_stats,
                    api_stats=api_stats,
                    duration=duration,
                    phases=phases_info,
                ))
        
        # Run subpath refinement if requested
        if refine and path:
            try:
                original_length = len(path)
                refined_path, improvement_desc = refine_path_subpaths(
                    path=path,
                    source_id=source_id,
                    target_id=target_id_resolved,
                    max_depth=max_depth,
                    max_nodes=max_nodes,
                    max_tracks=400,  # Phase 3 max_tracks for refinement
                    include_groups="album,single,appears_on,compilation",  # Phase 3 include_groups
                    market=market,
                    time_budget_seconds=8.0,
                )
                
                if len(refined_path) < original_length:
                    path = refined_path
            except Exception:
                # If refinement fails, continue with original path
                pass
        
        # Format and return result
        return json.loads(_format_json_output(
            source_id=source_id,
            source_name=source_name_resolved,
            target_id=target_id_resolved,
            target_name=target_name_resolved,
            path=path,
            stats=bfs_stats,
            api_stats=api_stats,
            duration=duration,
            phases=phases_info,
        ))
        
    except SpotifyRateLimited as exc:
        return {
            "error": f"Rate limited by Spotify: {exc}",
            "source": None,
            "target": None,
            "steps": 0,
            "path": [],
            "stats": {},
        }
    except SpotifyFetchFailed as exc:
        return {
            "error": f"Spotify API error: {exc.message}",
            "source": None,
            "target": None,
            "steps": 0,
            "path": [],
            "stats": {},
        }
    except Exception as e:
        return {
            "error": f"Unexpected error: {str(e)}",
            "source": None,
            "target": None,
            "steps": 0,
            "path": [],
            "stats": {},
        }


@app.route("/")
def index():
    """Render the main page."""
    return render_template("index.html")


@app.route("/api/compute", methods=["POST"])
def api_compute():
    """API endpoint for computing paths."""
    data = request.get_json()
    
    source_name = data.get("source", "").strip()
    target_name = data.get("target", "Drake").strip() or "Drake"
    widen = data.get("widen", False)
    max_depth = data.get("max_depth", 6)
    max_nodes = data.get("max_nodes", 20000)
    market = data.get("market", "US")
    refresh_cache = data.get("refresh_cache", False)
    refine = data.get("refine", True)  # Default to True for web interface
    
    if not source_name:
        return jsonify({
            "error": "Source artist name is required.",
            "source": None,
            "target": None,
            "steps": 0,
            "path": [],
            "stats": {},
        }), 400
    
    result = compute_path_web(
        source_name=source_name,
        target_name=target_name,
        widen=widen,
        max_depth=max_depth,
        max_nodes=max_nodes,
        market=market,
        refresh_cache=refresh_cache,
        refine=refine,
    )
    
    if "error" in result and result["error"]:
        status_code = 400 if "not found" in result["error"].lower() else 500
        return jsonify(result), status_code
    
    return jsonify(result)


def run_web_server(host="127.0.0.1", port=5000, debug=False, credentials="main", env_file=None):
    """Run the Flask web server."""
    _load_credentials(credentials, env_file)
    print(f"ℹ️  Starting web server on http://{host}:{port}")
    if credentials == "dev":
        print("ℹ️  Using DEV credentials (SPOTIFY_CLIENT_ID_DEV / SPOTIFY_CLIENT_SECRET_DEV)")
    app.run(host=host, port=port, debug=debug)


if __name__ == "__main__":
    import sys
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 5000
    run_web_server(port=port, debug=True)

