"""FastAPI backend for drake-number."""
import asyncio
from collections import OrderedDict
import os
import json
import logging
import time
import uuid
from collections import defaultdict
from contextlib import asynccontextmanager
from typing import Any, Callable, Dict, List, Optional, Literal

from fastapi import FastAPI, HTTPException, Query, Request, status
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from starlette.concurrency import run_in_threadpool
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request as StarletteRequest
from pydantic import BaseModel, Field
from slowapi import Limiter
from slowapi.util import get_remote_address
from slowapi.errors import RateLimitExceeded

from .cli import (
    _format_json_output,
    _resolve_target_artist,
    _normalize_include_groups,
)
from .config import Config, ConfigError, init_config, get_config
from .provider import init_provider, search_artist, get_artist, get_artist_neighbors
from .spotify_client import (
    reset_stats,
    get_stats,
    SpotifyFetchFailed,
    SpotifyRateLimited,
)
from . import cache, checked, musicbrainz
from .graph import ArtistGraph, DistanceTable, load_cached_graph
from . import game as game_mod
from .storage_factory import (
    get_result_store,
    get_neighbor_store,
    get_artist_search_store,
    init_storage,
)
from .bfs import FULL_GROUPS, FULL_TRACKS, shortest_path
from .cli import _compute_widening
from .path_refinement import refine_path_subpaths


# Lifespan context manager for startup/shutdown events
@asynccontextmanager
async def lifespan(app: FastAPI):
    """Handle startup and shutdown events."""
    # Startup
    global _app_config, MAX_DEPTH_CAP, MAX_NODES_CAP, MAX_TRACKS_CAP, SEARCH_RATE_LIMIT, COMPUTE_RATE_LIMIT
    global MAX_CONCURRENT_COMPUTE, _global_compute_semaphore
    
    try:
        _app_config = init_config(env_file=None)  # Use environment variables (Railway provides these)
    except ConfigError as e:
        logger.error(f"Configuration failed on startup: {e}")
        raise
    
    # Update global caps from config
    MAX_DEPTH_CAP = _app_config.max_depth
    MAX_NODES_CAP = _app_config.max_nodes
    MAX_TRACKS_CAP = _app_config.max_tracks
    SEARCH_RATE_LIMIT = f"{_app_config.search_rate_limit_per_minute}/minute"
    COMPUTE_RATE_LIMIT = f"{_app_config.compute_rate_limit_per_minute}/minute"
    MAX_CONCURRENT_COMPUTE = _app_config.max_concurrent_compute
    
    # Initialize global compute semaphore
    _global_compute_semaphore = asyncio.Semaphore(MAX_CONCURRENT_COMPUTE)
    
    # Initialize storage (SQLite by default, memory for testing)
    init_storage(use_memory=False)
    
    # Initialize provider (spotify or mock)
    init_provider(_app_config)
    
    # Set Spotify credentials from config (only needed for spotify provider)
    if _app_config.provider == "spotify":
        from .spotify_client import set_client_credentials
        set_client_credentials(_app_config.spotify_client_id, _app_config.spotify_client_secret)
        # Reads the artists people search for from MusicBrainz too.
        checked.start(name_of=lambda artist_id: (get_artist(artist_id) or {}).get("name", ""))
    
    logger.info("Configuration initialized successfully")
    
    yield  # App is running
    
    # Shutdown (if needed)
    # Cleanup code can go here if needed in the future


app = FastAPI(
    title="Drake Number API",
    description="API for finding collaboration paths between music artists",
    version="0.1.0",
    lifespan=lifespan,
)

# Configure logging
logger = logging.getLogger(__name__)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)

# Initialize rate limiter (per-IP, per-endpoint)
# Each endpoint uses a separate rate limit counter
limiter = Limiter(key_func=get_remote_address)
app.state.limiter = limiter

# Helper function to format wait time
def _format_wait_time(seconds: int) -> str:
    """Format seconds as hours/minutes/seconds."""
    hours = seconds // 3600
    minutes = (seconds % 3600) // 60
    secs = seconds % 60
    
    wait_time_parts = []
    if hours > 0:
        wait_time_parts.append(f"{hours} hour{'s' if hours != 1 else ''}")
    if minutes > 0:
        wait_time_parts.append(f"{minutes} minute{'s' if minutes != 1 else ''}")
    if secs > 0 and hours == 0:  # Only show seconds if less than an hour
        wait_time_parts.append(f"{secs} second{'s' if secs != 1 else ''}")
    
    return ", ".join(wait_time_parts) if wait_time_parts else "a moment"

# Custom rate limit exception handler with structured error response
def rate_limit_exceeded_handler(request: Request, exc: RateLimitExceeded):
    """
    Custom handler for rate limit exceptions.
    Returns structured error response with retry_after_seconds.
    """
    # Calculate retry_after_seconds from the rate limit window
    # slowapi uses a rolling window, so we estimate based on the limit string
    # For "X/minute", the window is 60 seconds, so retry_after is typically ~60 seconds
    # For simplicity, we'll use 60 seconds for per-minute limits
    retry_after_seconds = 60
    
    # Try to extract from the exception message if available
    # The limit info might be in exc.detail or similar, but slowapi doesn't expose it directly
    # So we use a conservative 60 seconds for per-minute rate limits
    
    request_id = getattr(request.state, "request_id", None) or str(uuid.uuid4())
    
    return JSONResponse(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        content={
            "code": "RATE_LIMITED",
            "message": "Rate limit exceeded. Please try again later.",
            "retry_after_seconds": retry_after_seconds,
            "request_id": request_id,
        },
        headers={"Retry-After": str(retry_after_seconds)},
    )

app.add_exception_handler(RateLimitExceeded, rate_limit_exceeded_handler)

# Add request ID middleware (must be before CORS, but add after CORS so it runs first)
class RequestIDMiddleware(BaseHTTPMiddleware):
    """Middleware to add request ID to requests and responses."""
    
    async def dispatch(self, request: StarletteRequest, call_next):
        # Generate or retrieve request ID
        request_id = request.headers.get("X-Request-ID")
        if not request_id:
            request_id = str(uuid.uuid4())
        
        # Set on request state
        request.state.request_id = request_id
        
        # Process request
        response = await call_next(request)
        
        # Add request ID to response headers
        response.headers["X-Request-ID"] = request_id
        
        return response

# Add CORS middleware to allow requests from frontend
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ],
    allow_origin_regex=r"https://.*\.vercel\.app",  # Allows all Vercel preview and production deployments
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Add request ID middleware (after CORS so it runs first - middleware runs in reverse order)
app.add_middleware(RequestIDMiddleware)

# Server-side maximums (caps that override client input) - initialized in lifespan startup
_app_config: Optional[Config] = None
MAX_DEPTH_CAP = 8  # Server-side cap for max_depth (default, updated from config in startup)
MAX_NODES_CAP = 50000  # Server-side cap for max_nodes (default, updated from config in startup)
MAX_TRACKS_CAP = 400  # Server-side cap for max_tracks (default, updated from config in startup)
SEARCH_RATE_LIMIT = "60/minute"  # Rate limit for search endpoint (default, updated from config in startup)
COMPUTE_RATE_LIMIT = "8/minute"  # Rate limit for compute endpoint (default, updated from config in startup)
MAX_CONCURRENT_COMPUTE = 2  # Global max concurrent compute requests (default, updated from config in startup)

# Concurrency tracking for compute requests
_compute_concurrency_lock = asyncio.Lock()  # Protects the tracking dictionaries
_per_ip_compute_count: Dict[str, int] = defaultdict(int)  # Track concurrent compute per IP
_global_compute_semaphore: Optional[asyncio.Semaphore] = None  # Global semaphore for compute requests

# Note: Startup/shutdown logic is now handled by the lifespan context manager above


# Request/Response models
class ArtistInput(BaseModel):
    """Artist input - either ID or name."""
    id: Optional[str] = Field(None, description="Spotify artist ID")
    name: Optional[str] = Field(None, description="Artist name to search for")


class ComputeRequest(BaseModel):
    """Request model for compute endpoint."""
    source: ArtistInput = Field(..., description="Source artist (ID or name required)")
    target: ArtistInput = Field(
        default_factory=lambda: ArtistInput(name="Drake"),
        description="Target artist (default: Drake)"
    )
    mode: Literal["fast", "widen"] = Field("fast", description="Search mode: fast or widen")
    max_depth: int = Field(6, ge=1, le=20, description="Maximum BFS depth (server cap: 8)")
    max_nodes: int = Field(20000, ge=1, le=200000, description="Maximum nodes to expand (server cap: 50000)")
    max_tracks: Optional[int] = Field(None, ge=1, le=1000, description="Max tracks per artist (server cap: 400, fast mode only)")
    include_groups: Optional[str] = Field(None, description="Album types (fast mode only)")
    market: str = Field("US", description="Market code for track availability")
    refine: bool = Field(True, description="Enable subpath refinement to find shorter paths")


class ErrorResponse(BaseModel):
    """Error response model."""
    error: str
    error_type: str
    source: Optional[Dict] = None
    target: Optional[Dict] = None
    steps: int = 0
    path: List[Dict] = []
    stats: Dict = {}


@app.get("/api/health")
async def health(request: Request):
    """Health check endpoint."""
    request_id = getattr(request.state, "request_id", "unknown")
    logger.debug(f"[{request_id}] GET /api/health")
    return {"status": "ok", "request_id": request_id}


DRAKE_ID = "3TVXtAsR1Inumwj472S9r4"
_TABLE_TTL_SECONDS = 600
_distance_tables: Dict[str, tuple] = {}  # target_id -> (built_at, DistanceTable, saved artist count)
_distance_lock = asyncio.Lock()


async def _distance_table(target_id: str) -> DistanceTable:
    """Precomputed BFS from ``target_id`` over the cached graph, rebuilt every 10 min."""
    from starlette.concurrency import run_in_threadpool
    import time as _time

    async with _distance_lock:
        entry = _distance_tables.get(target_id)
        if entry and _time.time() - entry[0] < _TABLE_TTL_SECONDS:
            return entry[1]

        def build() -> tuple:
            store = get_neighbor_store()
            saved = len({artist for artist, _ in store.iter_neighbor_maps()})
            return load_cached_graph(store).bfs_from(target_id), saved

        table, saved = await run_in_threadpool(build)
        _distance_tables[target_id] = (_time.time(), table, saved)
        return table


@app.get("/api/drake-number/{artist_id}")
async def drake_number(artist_id: str, target: str = Query(DRAKE_ID)):
    """O(1) lookup of an artist's distance to ``target`` (Drake by default).

    Answers from a single-source BFS over every collaboration already in the
    cache, so it makes no API calls. Artists the cache hasn't reached yet come
    back with ``drake_number: null``; run /api/compute for a live search.
    """
    table = await _distance_table(target)
    g = table.graph
    return {
        "artist_id": artist_id,
        "target_id": target,
        "drake_number": table.distance(artist_id),
        "path": table.path(artist_id),
        "graph": {"artists": len(g), "collaborations": g.edge_count},
        # Artists saved from live searches, apart from the data that ships with the app.
        "saved_artists": _distance_tables[target][2],
    }


@app.get("/api/routes")
async def routes(
    source: str = Query(..., max_length=64),
    target: str = Query(..., max_length=64),
    max_songs_per_step: int = Query(6, ge=1, le=20),
):
    """Every shortest route between two artists that the cache knows, as a tree of songs.

    Uses the precomputed BFS from ``target`` (no API calls). Path finder calls
    this after a search to draw all the equally short routes, not just one.
    """
    table = await _distance_table(target)
    result = table.routes(source, max_songs_per_step=max_songs_per_step)
    if result is None:
        raise HTTPException(status_code=404, detail="No known route between those artists yet.")
    return result


# ----- Six Degrees game -----------------------------------------------------
_GAME_TTL_SECONDS = 600
_game_state: Dict[str, Any] = {"built_at": 0.0, "game": None}
_game_lock = asyncio.Lock()


def _game_neighbor_maps() -> Dict[str, Dict[str, Any]]:
    """The game's artists and songs: MusicBrainz only, or sample data in mock mode.

    Spotify's developer policy doesn't allow games, so nothing that came from
    Spotify may be used here, including songs saved from Path finder searches.
    """
    if get_config().provider != "mock":
        return musicbrainz.shipped().neighbor_maps()
    maps: Dict[str, Dict[str, Any]] = {}
    for artist_id, neighbors in get_neighbor_store().iter_neighbor_maps():
        maps.setdefault(artist_id, {}).update(neighbors)
    from . import mock_provider

    for artist_id, neighbors in mock_provider._load_fixture().get("neighbors", {}).items():
        maps.setdefault(artist_id, {}).update(neighbors)
    return maps


def _track_popularity() -> Callable[[str], Optional[int]]:
    """A lookup of how well known each song is, 0-100."""
    if get_config().provider == "mock":
        from . import mock_provider

        return lambda track_id: mock_provider._load_fixture().get("tracks", {}).get(track_id, {}).get("popularity")
    return musicbrainz.shipped().song_popularity().get


def _artist_popularity() -> Dict[str, int]:
    if get_config().provider == "mock":
        from . import mock_provider

        return {a["id"]: a.get("popularity", 0) for a in mock_provider._load_fixture().get("artists", [])}
    return dict.fromkeys(musicbrainz.shipped().well_known(), 100)


async def _game() -> game_mod.Game:
    """The game over the cached collaboration graph; rebuilt every 10 minutes.

    Runs in progress keep working across a rebuild because they're carried over.
    """
    from starlette.concurrency import run_in_threadpool
    import time as _time

    async with _game_lock:
        current = _game_state["game"]
        if current is not None and _time.time() - _game_state["built_at"] < _GAME_TTL_SECONDS:
            return current

        def build() -> game_mod.Game:
            graph = ArtistGraph.from_neighbor_maps(_game_neighbor_maps())
            g = game_mod.Game(
                graph,
                track_popularity=_track_popularity(),
                artist_popularity=_artist_popularity(),
                min_degree=int(os.getenv("GAME_MIN_DEGREE", "2")),
                # Puzzles start and end on names people know. Any artist can be a step between.
                min_popularity=None if get_config().provider == "mock" else 1,
            )
            if current is not None:
                g._runs = current._runs  # keep in-flight games
            return g

        _game_state["game"] = await run_in_threadpool(build)
        _game_state["built_at"] = _time.time()
        return _game_state["game"]


def _new_york_date() -> str:
    from datetime import datetime
    from zoneinfo import ZoneInfo

    return datetime.now(ZoneInfo("America/New_York")).strftime("%Y-%m-%d")


class GameStartRequest(BaseModel):
    mode: Literal["daily", "random", "custom"] = "daily"
    source_id: Optional[str] = None
    target_id: Optional[str] = None
    source_name: Optional[str] = None  # typed text when nothing was picked from the dropdown
    target_name: Optional[str] = None


class GameGuessRequest(BaseModel):
    run_id: str
    guess: str = Field(..., min_length=1, max_length=200)


class GameRunRequest(BaseModel):
    run_id: str


def _game_error(exc: Exception) -> HTTPException:
    return HTTPException(status_code=400, detail=str(exc))


def _run_payload(g: game_mod.Game, run: game_mod.Run) -> Dict[str, Any]:
    p = run.puzzle
    return {
        "run_id": run.run_id,
        "puzzle": {
            "puzzle_id": p.puzzle_id,
            "source": {"id": p.source_id, "name": p.source_name},
            "target": {"id": p.target_id, "name": p.target_name},
            "par": p.par,
            "time_limit": p.time_limit,
        },
        "seconds_left": round(g.seconds_left(run), 1),
        "chain": [
            {"artist_name": h.artist_name, "track_name": h.track_name,
             "rarity": game_mod.rarity_points(h.popularity)}
            for h in run.hops
        ],
        "finished": run.finished,
    }


@app.post("/api/game/start")
async def game_start(body: GameStartRequest):
    g = await _game()
    try:
        if body.mode == "custom":
            source = g.resolve_artist(body.source_id or body.source_name or "")
            target = g.resolve_artist(body.target_id or body.target_name or "")
            puzzle = g.custom(source, target)
        elif body.mode == "random":
            puzzle = g.random_puzzle()
        else:
            puzzle = g.daily(_new_york_date())
    except game_mod.GameError as exc:
        raise _game_error(exc)
    return _run_payload(g, g.start(puzzle))


_VERIFY_GROUPS = "album,single,appears_on,compilation"
_VERIFY_STORE_GROUPS = "game-verified"  # its own cache key; merged into the graph like the rest
MAX_VERIFICATIONS_PER_RUN = 6
_verify_misses: "OrderedDict[tuple, bool]" = OrderedDict()  # (artist, guess) we already checked: no song
_verify_lock = asyncio.Lock()


async def _verify_link(current_id: str, current_name: str, guess: str) -> Optional[Dict[str, str]]:
    """Check Spotify for a song between ``current_id`` and the guessed artist.

    Returns the new link (artist id/name and track) and saves it to the neighbor
    store in both directions, or returns None if there's no such song.
    """
    from starlette.concurrency import run_in_threadpool

    key = (current_id, game_mod.normalize(guess))
    if key in _verify_misses:
        return None

    def work() -> Optional[Dict[str, str]]:
        found = search_artist(guess.strip(), limit=3) or []
        exact = [a for a in found if game_mod.normalize(a.get("name", "")) == key[1]]
        candidates = [a for a in (exact or found[:1]) if a.get("id") and a["id"] != current_id]
        if not candidates:
            return None
        mine = get_artist_neighbors(current_id, max_tracks=MAX_TRACKS_CAP, include_groups=_VERIFY_GROUPS)
        for a in candidates:
            if a["id"] in mine:
                return {"artist_id": a["id"], "artist_name": a.get("name", guess), **_link(mine[a["id"]])}
        for a in candidates:  # their discography may list a song ours missed
            theirs = get_artist_neighbors(a["id"], max_tracks=MAX_TRACKS_CAP, include_groups=_VERIFY_GROUPS)
            if current_id in theirs:
                return {"artist_id": a["id"], "artist_name": a.get("name", guess), **_link(theirs[current_id])}
        return None

    def _link(info: Dict[str, Any]) -> Dict[str, str]:
        return {"track_id": info.get("track_id", ""), "track_name": info.get("track_name", ""),
                "cover_url": info.get("cover_url", "")}

    async with _verify_lock:  # one live check at a time keeps us under Spotify's limits
        try:
            link = await run_in_threadpool(work)
        except Exception as exc:  # rate limited, auth, network: treat as "couldn't confirm"
            logger.warning(f"game verify failed for {current_id} / {guess!r}: {exc}")
            return None
    if link is None:
        _verify_misses[key] = True
        while len(_verify_misses) > 5000:
            _verify_misses.popitem(last=False)
        return None

    store = get_neighbor_store()
    track = {"track_id": link["track_id"], "track_name": link["track_name"], "cover_url": link["cover_url"]}
    for a, b, b_name in ((current_id, link["artist_id"], link["artist_name"]),
                         (link["artist_id"], current_id, current_name)):
        existing = store.get_artist_neighbors(
            artist_id=a, include_groups=_VERIFY_STORE_GROUPS, max_tracks=0, market="US"
        ) or {}
        existing[b] = {**track, "neighbor_name": b_name}
        store.set_artist_neighbors(
            artist_id=a, include_groups=_VERIFY_STORE_GROUPS, max_tracks=0, market="US", neighbors=existing
        )
    _forget_cached_graphs()
    logger.info(f"game verified new link {current_name} <-> {link['artist_name']} via {link['track_name']!r}")
    return link


def _forget_cached_graphs() -> None:
    """A new collaboration was saved: rebuild the game, Drake numbers and known routes."""
    _game_state["built_at"] = 0.0
    _distance_tables.clear()


@app.post("/api/game/guess")
async def game_guess(body: GameGuessRequest):
    g = await _game()
    verified = None
    try:
        before = len(g.get_run(body.run_id).hops)
        g.guess(body.run_id, body.guess)
    except game_mod.UnknownLink as exc:
        # Not in our graph. In sample-data mode, try the pretend live check.
        run = g.get_run(body.run_id)
        if get_config().provider != "mock":  # no Spotify data in the game
            raise _game_error(exc)
        if run.verifications >= MAX_VERIFICATIONS_PER_RUN:
            raise _game_error(exc)
        run.verifications += 1
        import time as _time

        t0 = _time.time()
        verified = await _verify_link(exc.current_id, g.graph.name(g.graph.index_of(exc.current_id)), exc.guess)
        g.credit_time(body.run_id, _time.time() - t0)  # waiting on Spotify doesn't cost the player
        if verified is None:
            raise _game_error(exc)
        g = await _game()  # rebuilt with the new song
        try:
            g.guess(body.run_id, verified["artist_id"])
        except game_mod.GameError as exc2:
            raise _game_error(exc2)
    except game_mod.GameError as exc:
        raise _game_error(exc)
    run = g.get_run(body.run_id)
    added = [
        {
            "artist_id": h.artist_id,
            "artist_name": h.artist_name,
            "track_name": h.track_name,
            "rarity": game_mod.rarity_points(h.popularity),
        }
        for h in run.hops[before:]
    ]
    return {
        "hop": added[0],
        "hops": added,  # 2 when the last step to the end artist was filled in for you
        "verified": (
            {"artist_name": verified["artist_name"], "track_name": verified["track_name"]} if verified else None
        ),  # a real song we didn't know about until this guess
        "reached": run.finished,
        "seconds_left": round(g.seconds_left(run), 1),
    }


@app.post("/api/game/undo")
async def game_undo(body: GameRunRequest):
    g = await _game()
    try:
        g.undo(body.run_id)
        return _run_payload(g, g.get_run(body.run_id))
    except game_mod.GameError as exc:
        raise _game_error(exc)


@app.post("/api/game/finish")
async def game_finish(body: GameRunRequest):
    g = await _game()
    try:
        return g.finish(body.run_id)
    except game_mod.GameError as exc:
        raise _game_error(exc)


@app.get("/api/game/suggest")
async def game_suggest(q: str = Query("", max_length=100)):
    return (await _game()).suggest(q)


@app.get("/api/artist/{artist_id}")
async def get_artist_by_id(artist_id: str):
    """
    Get artist metadata by ID.
    
    Returns artist info with id, name, and image_url.
    """
    try:
        artist_info = get_artist(artist_id)
        return artist_info
    except SpotifyFetchFailed as exc:
        return JSONResponse(
            status_code=status.HTTP_502_BAD_GATEWAY,
            content={
                "code": "SERVER_ERROR",
                "message": "Failed to fetch artist from Spotify",
                "details": str(exc),
                "error": f"Failed to fetch artist: {exc}",
            }
        )
    except Exception as e:
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={
                "code": "SERVER_ERROR",
                "message": "Internal server error",
                "details": str(e),
                "error": f"Internal server error: {str(e)}",
            }
        )


@app.get("/api/search")
@limiter.limit(SEARCH_RATE_LIMIT)  # Rate limit from config (default: 60/minute per IP)
async def search_artists(
    request: Request,
    q: str = Query(..., description="Search query string"),
    limit: int = Query(8, ge=1, le=50, description="Maximum number of results"),
    market: str = Query("US", description="Market code for search"),
):
    """
    Search for artists by name.
    
    Returns a list of artists with id, name, image_url, and popularity.
    Results are cached for 7 days. Exact name matches are prioritized.
    """
    request_id = getattr(request.state, "request_id", "unknown")
    start_time = time.time()
    
    logger.info(f"[{request_id}] GET /api/search | q={q} | limit={limit} | market={market}")
    
    if not q or not q.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Query parameter 'q' is required and cannot be empty"
        )
    
    # Normalize query for cache key
    normalized_query = q.strip().lower()
    
    # Check cache first
    search_store = get_artist_search_store()
    SEARCH_TTL = 7 * 24 * 60 * 60  # 7 days
    cached_results = search_store.get_api_search(normalized_query, limit, market, SEARCH_TTL)
    if cached_results is not None:
        duration = time.time() - start_time
        logger.info(f"[{request_id}] Cache HIT | duration={duration:.3f}s | q={q}")
        return cached_results
    
    # Not in cache, fetch from provider
    try:
        # Use provider to search for artists
        provider_results = search_artist(q, limit=limit, refresh_cache=False)
        
        # Build results with all required fields
        # Provider.search_artist now returns image_url directly (for both spotify and mock)
        results: List[Dict[str, Any]] = []
        for artist in provider_results:
            artist_id = artist.get("id")
            if not artist_id:
                continue
            
            # If image_url is missing, try to fetch it via get_artist (fallback)
            image_url = artist.get("image_url")
            if not image_url:
                try:
                    artist_detail = get_artist(artist_id)
                    image_url = artist_detail.get("image_url")
                except Exception:
                    image_url = None
            
            results.append({
                "id": artist_id,
                "name": artist.get("name", ""),
                "image_url": image_url,
                "popularity": artist.get("popularity", 0),
            })
        
        # Sort: exact name match first (case-insensitive), then by popularity
        query_lower = q.lower().strip()
        exact_matches = []
        other_results = []
        
        for artist in results:
            if artist.get("name", "").lower() == query_lower:
                exact_matches.append(artist)
            else:
                other_results.append(artist)
        
        # Sort exact matches by popularity (descending)
        exact_matches.sort(key=lambda x: x.get("popularity", 0), reverse=True)
        # Sort other results by popularity (descending)
        other_results.sort(key=lambda x: x.get("popularity", 0), reverse=True)
        
        # Combine: exact matches first, then others
        sorted_results = exact_matches + other_results
        
        # Cache the results
        search_store.set_api_search(normalized_query, limit, market, sorted_results)
        
        duration = time.time() - start_time
        logger.info(
            f"[{request_id}] Cache MISS | duration={duration:.3f}s | q={q} | results={len(sorted_results)}"
        )
        
        return sorted_results
        
    except SpotifyRateLimited as exc:
        wait_time_str = _format_wait_time(exc.retry_after_seconds)
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={
                "code": "RATE_LIMITED",
                "message": f"Rate limited by Spotify. Please try again in {wait_time_str}.",
                "retry_after_seconds": exc.retry_after_seconds,
                "wait_time": wait_time_str,
            }
        )
    except SpotifyFetchFailed as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Spotify API error: {exc.message}"
        )
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Internal server error: {str(e)}"
        )


async def _with_known_route(result: Any) -> Any:
    """Swap in a shorter route if the cached graph knows one.

    Game players can teach the cache songs the live search skipped (it fetches
    a capped number of tracks per artist). Any route found that way is real,
    so if it's shorter than what this search returned, show it instead.
    """
    if not isinstance(result, dict) or not result.get("source") or not result.get("target"):
        return result
    source_id, target_id = result["source"].get("id"), result["target"].get("id")
    if not source_id or not target_id:
        return result
    try:
        table = await _distance_table(target_id)
    except Exception:
        return result
    known = table.path(source_id)
    steps = result.get("steps") or 0
    if not known or (steps and len(known) >= steps):
        return result
    from starlette.concurrency import run_in_threadpool

    def reformat() -> Dict[str, Any]:
        try:
            return _reformat(True)
        except Exception:  # images are a nice-to-have
            return _reformat(False)

    def _reformat(images: bool) -> Dict[str, Any]:
        stats = result.get("stats", {}) or {}
        out = json.loads(_format_json_output(
            source_id=source_id,
            source_name=result["source"].get("name", ""),
            target_id=target_id,
            target_name=result["target"].get("name", ""),
            path=known,
            stats={"nodes_visited": stats.get("nodes_visited", 0)},
            api_stats={"api_calls": stats.get("api_calls", 0)},
            duration=float(stats.get("duration", 0) or 0),
            phases=stats.get("phases") or None,
            enrich_images=images,
        ))
        out["shorter_route_from_cache"] = True
        out["search_found_steps"] = steps or None
        return out

    try:
        return await run_in_threadpool(reformat)
    except Exception:
        return result


# Longest a search waits for MusicBrainz, counted from its start. Checking goes on after that.
CHECK_SECONDS = 20.0


@app.post("/api/compute", response_model=None)
@limiter.limit(COMPUTE_RATE_LIMIT)  # Rate limit from config
async def compute_path(
    request: Request,  # FastAPI Request object (required by slowapi)
    body: ComputeRequest,  # Renamed to avoid conflict
):
    """
    Compute shortest collaboration path between two artists.

    Returns JSON with path, stats, and metadata. ``coverage`` says whether the
    answer is settled or only the best so far.
    """
    started = time.monotonic()
    reader = checked.reader()
    if reader and body.source.id and body.target.id:  # start while the search runs
        await run_in_threadpool(reader.check, body.source.id, body.target.id)
    answer = await _live_search(request, body)
    if not reader:
        return answer
    try:
        return await _second_opinion(reader, answer, body, started)
    except Exception as exc:  # never lose an answer over the extra check
        logger.warning(f"second opinion failed: {exc!r}")
        return answer


async def _second_opinion(reader: checked.Reader, answer: Any, body: ComputeRequest, started: float) -> Any:
    """Compare a search's answer with MusicBrainz: use a shorter route if there is one, and say how sure we are.

    Also turns "no path" and Spotify trouble into a route when MusicBrainz knows one.
    """
    if isinstance(answer, JSONResponse):
        failed = json.loads(answer.body)
        if failed.get("code") not in ("NO_PATH", "SERVER_ERROR") and failed.get("error_type") not in (
                "rate_limited", "spotify_api_error"):
            return answer  # busy, or no such artist
        result: Dict[str, Any] = {"source": failed.get("source"), "target": failed.get("target"), "steps": 0,
                                  "path": [], "stats": failed.get("stats") or {}}
    elif isinstance(answer, dict):
        failed, result = None, answer
    else:
        return answer
    for side, asked in (("source", body.source), ("target", body.target)):
        if not (result.get(side) or {}).get("id"):
            if not asked.id:
                return answer
            result[side] = {"id": asked.id, "name": asked.name or "", "image_url": None}
    source, target = result["source"], result["target"]
    steps = result.get("steps") or 0

    def left(limit: float) -> float:
        return limit - (time.monotonic() - started)

    if steps != 1:
        check = await run_in_threadpool(reader.check, source["id"], target["id"])
        if check:  # for a two-song answer, only a song together could be shorter
            event = check.direct if steps == 2 else check.done
            await run_in_threadpool(event.wait, max(0.0, left(CHECK_SECONDS)))
        _distance_tables.clear()
        result = await _with_known_route(result)
        if (result.get("steps") or 0) not in (1, 2):
            table = await _distance_table(target["id"])
            # Spotify may know one half of a link and MusicBrainz the other.
            for mine, theirs in ((source["id"], target["id"]), (target["id"], source["id"])):
                await run_in_threadpool(reader.songs_with_names, mine, _spotify_friends(table.graph, theirs), left(CHECK_SECONDS))
            _distance_tables.clear()
            result = await _with_known_route(result)
            table = await _distance_table(target["id"])
            names = await run_in_threadpool(_split_middles, table.graph, source["id"], target["id"])
            if names and await run_in_threadpool(reader.join_shared_names, names, left(CHECK_SECONDS)):
                _distance_tables.clear()
                result = await _with_known_route(result)

    for side, was in (("source", source), ("target", target)):  # a failed lookup leaves these blank
        if not result[side].get("name"):
            artist = checked.name_of(was["id"])
            result[side] = {**result[side], "id": was["id"], "name": was.get("name") or artist or was["id"]}
    result["coverage"] = await run_in_threadpool(
        reader.coverage, result["source"], result["target"], result.get("steps") or 0)
    if failed is not None and not result.get("steps"):
        return JSONResponse(status_code=answer.status_code, content={**failed, "coverage": result["coverage"]})
    return result


def _spotify_friends(graph: ArtistGraph, artist_id: str) -> List[str]:
    """Names of an artist's collaborators that came from Spotify."""
    i = graph.index_of(artist_id)
    return [] if i is None else sorted(
        graph.name(v) for v in graph.neighbors(i) if not musicbrainz.is_musicbrainz_id(graph.artist_id(v)))


def _split_middles(graph: ArtistGraph, source_id: str, target_id: str) -> List[str]:
    """MusicBrainz ids of artists who look like the missing middle: one name next to both ends, under two ids."""
    sides = []
    for artist_id in (source_id, target_id):
        i = graph.index_of(artist_id)
        sides.append({} if i is None else {graph.artist_id(v): musicbrainz.plain(graph.name(v)) for v in graph.neighbors(i)})
    names = set(sides[0].values()) & set(sides[1].values())
    return sorted({a for side in sides for a, name in side.items() if name in names and musicbrainz.is_musicbrainz_id(a)})


def _graph_nodes(graph: ArtistGraph, artist_id: str) -> List[str]:
    """Where a ``mb:`` artist is in the graph.

    Usually under their Spotify id. Most artists have no Spotify link in
    MusicBrainz, and those are joined to the Spotify artist with their name and
    a shared collaborator, so look for the name last.
    """
    nodes = [i for i in checked.graph_ids(artist_id) if i in graph]
    if nodes:
        return nodes
    name = musicbrainz.plain(checked.name_of(artist_id))
    same = [v for v in range(len(graph)) if musicbrainz.plain(graph.name(v)) == name]
    return [graph.artist_id(max(same, key=lambda v: len(list(graph.neighbors(v)))))] if same else []


class CheckRequest(BaseModel):
    source: str = Field(..., min_length=1, max_length=120)
    target: str = Field(..., min_length=1, max_length=120)


@app.post("/api/check", response_model=None)
@limiter.limit("30/minute")
async def check_pair(request: Request, body: CheckRequest):
    """The answer for two artist names from saved songs and MusicBrainz alone.

    Never calls Spotify, so the nightly accuracy check can use it.
    """
    reader = checked.reader()
    if not reader:
        raise HTTPException(status_code=503, detail="MusicBrainz reading is off.")
    try:
        ids = [await run_in_threadpool(reader.find_by_name, name, 60.0) for name in (body.source, body.target)]
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"MusicBrainz is busy: {exc!r}")
    for artist_id, name in zip(ids, (body.source, body.target)):
        if not artist_id:
            raise HTTPException(status_code=404, detail=f"MusicBrainz has no artist called {name!r}")
    check = await run_in_threadpool(reader.check, *ids)
    if check:
        await run_in_threadpool(check.done.wait, 90.0)
    _distance_tables.clear()
    graph = (await _distance_table(ids[1])).graph
    source, target = [await run_in_threadpool(_graph_nodes, graph, i) for i in ids]
    best = None
    for target_id in target:
        table = await _distance_table(target_id)
        for source_id in source:
            path = table.path(source_id)
            if path and (best is None or len(path) < len(best)):
                best = path
    steps = len(best) if best else 0
    coverage = await run_in_threadpool(
        reader.coverage, {"id": ids[0], "name": body.source}, {"id": ids[1], "name": body.target}, steps)
    return {"steps": steps, "path": best or [], "coverage": coverage}


async def _live_search(
    request: Request,  # FastAPI Request object (required by slowapi)
    body: ComputeRequest,  # Renamed to avoid conflict
):
    """
    Compute shortest collaboration path between two artists.
    
    Returns JSON with path, stats, and metadata.
    """
    # Get request ID (with fallback to generated one if middleware didn't set it)
    request_id = getattr(request.state, "request_id", None)
    if not request_id:
        # Fallback: generate one if middleware didn't run
        request_id = str(uuid.uuid4())
        request.state.request_id = request_id
    
    start_time = time.time()
    
    # Extract source/target identifiers for logging (safe - no secrets)
    source_id_or_name = body.source.id or body.source.name or "unknown"
    target_id_or_name = body.target.id or body.target.name or "unknown"
    
    logger.info(
        f"[{request_id}] POST /api/compute | source={source_id_or_name} | target={target_id_or_name} | mode={body.mode}"
    )
    
    # Concurrency guard: per-IP and global limits
    client_ip = get_remote_address(request)
    semaphore_acquired = False
    
    # Check per-IP limit (max 1 concurrent compute per IP)
    async with _compute_concurrency_lock:
        if _per_ip_compute_count[client_ip] >= 1:
            return JSONResponse(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                content={
                    "code": "COMPUTE_BUSY",
                    "message": "Compute in progress—try again soon",
                    "request_id": request_id,
                },
            )
        
        # Check global limit by inspecting semaphore value
        if _global_compute_semaphore is None:
            # Config not initialized yet, allow the request but log warning
            logger.warning(f"[{request_id}] Global compute semaphore not initialized, allowing request")
        elif _global_compute_semaphore._value == 0:
            # All slots taken - cannot proceed
            return JSONResponse(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                content={
                    "code": "COMPUTE_BUSY",
                    "message": "Compute in progress—try again soon",
                    "request_id": request_id,
                },
            )
        
        # Increment per-IP counter
        _per_ip_compute_count[client_ip] += 1
    
    # Acquire global semaphore (blocking)
    try:
        if _global_compute_semaphore is not None:
            await _global_compute_semaphore.acquire()
            semaphore_acquired = True
        
        # Proceed with compute logic
    except Exception as guard_error:
        # If semaphore acquisition fails, decrement per-IP counter and return error
        async with _compute_concurrency_lock:
            _per_ip_compute_count[client_ip] -= 1
            if _per_ip_compute_count[client_ip] == 0:
                del _per_ip_compute_count[client_ip]
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={
                "code": "SERVER_ERROR",
                "message": "Internal server error",
                "details": f"Failed to acquire compute slot: {str(guard_error)}",
                "request_id": request_id,
            },
        )
    
    try:
        # Validate that at least one of id or name is provided for source
        if not body.source.id and not body.source.name:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Source artist must have either 'id' or 'name'"
            )
        
        # Validate that at least one of id or name is provided for target
        if not body.target.id and not body.target.name:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Target artist must have either 'id' or 'name'"
            )
        
        # Resolve source artist
        if body.source.id:
            source_id = body.source.id
            try:
                source_info = get_artist(source_id)
                source_name = source_info.get("name") if isinstance(source_info, dict) else source_id
            except Exception:
                source_name = source_id
        else:
            # Search by name
            artists = search_artist(body.source.name, limit=1, refresh_cache=False)
            if not artists:
                return JSONResponse(
                    status_code=status.HTTP_404_NOT_FOUND,
                    content={
                        "code": "NOT_FOUND",
                        "message": f"No artist found matching {body.source.name!r}",
                        "details": "Please select an artist from the dropdown suggestions.",
                        "error": f"No artist found matching {body.source.name!r}",
                        "error_type": "artist_not_found",
                        "source": None,
                        "target": None,
                        "steps": 0,
                        "path": [],
                        "stats": {},
                    }
                )
            source_artist = artists[0]
            source_name = source_artist.get("name")
            source_id = source_artist.get("id")
            
            if not source_id:
                return JSONResponse(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    content={
                        "code": "SERVER_ERROR",
                        "message": "Invalid artist data",
                        "details": "Resolved source artist has no id",
                        "error": "Resolved source artist has no id",
                        "error_type": "invalid_artist_data",
                        "source": None,
                        "target": None,
                        "steps": 0,
                        "path": [],
                        "stats": {},
                    }
                )
        
        # Resolve target artist
        if body.target.id:
            target_id = body.target.id
            try:
                target_info = get_artist(target_id)
                target_name = target_info.get("name") if isinstance(target_info, dict) else target_id
            except Exception:
                target_name = target_id
        else:
            # Search by name or use default
            target_name = body.target.name or "Drake"
            target_id, target_name_resolved = _resolve_target_artist(
                target_name=target_name,
                target_id=None,
                refresh_cache=False,
            )
            target_name = target_name_resolved
        
        # Apply server-side caps (override client input if necessary)
        actual_max_depth = min(body.max_depth, MAX_DEPTH_CAP)
        actual_max_nodes = min(body.max_nodes, MAX_NODES_CAP)
        actual_max_tracks = min(body.max_tracks, MAX_TRACKS_CAP) if body.max_tracks else None
        
        # Validate that server-side caps were not exceeded
        if body.max_depth > MAX_DEPTH_CAP:
            duration = time.time() - start_time
            error_response = {
                "code": "LIMIT_EXCEEDED",
                "message": f"max_depth exceeds server limit of {MAX_DEPTH_CAP}",
                "details": f"Requested: {body.max_depth}, Server cap: {MAX_DEPTH_CAP}",
                "error": f"max_depth ({body.max_depth}) exceeds server limit ({MAX_DEPTH_CAP})",
                "error_type": "limit_exceeded",
                "source": None,
                "target": None,
                "steps": 0,
                "path": [],
                "stats": {},
                "request_id": request_id,
            }
            logger.warning(f"[{request_id}] LIMIT_EXCEEDED | duration={duration:.3f}s | max_depth={body.max_depth} > {MAX_DEPTH_CAP}")
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=error_response
            )
        
        if body.max_nodes > MAX_NODES_CAP:
            duration = time.time() - start_time
            error_response = {
                "code": "LIMIT_EXCEEDED",
                "message": f"max_nodes exceeds server limit of {MAX_NODES_CAP}",
                "details": f"Requested: {body.max_nodes}, Server cap: {MAX_NODES_CAP}",
                "error": f"max_nodes ({body.max_nodes}) exceeds server limit ({MAX_NODES_CAP})",
                "error_type": "limit_exceeded",
                "source": None,
                "target": None,
                "steps": 0,
                "path": [],
                "stats": {},
                "request_id": request_id,
            }
            logger.warning(f"[{request_id}] LIMIT_EXCEEDED | duration={duration:.3f}s | max_nodes={body.max_nodes} > {MAX_NODES_CAP}")
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=error_response
            )
        
        if body.max_tracks and body.max_tracks > MAX_TRACKS_CAP:
            duration = time.time() - start_time
            error_response = {
                "code": "LIMIT_EXCEEDED",
                "message": f"max_tracks exceeds server limit of {MAX_TRACKS_CAP}",
                "details": f"Requested: {body.max_tracks}, Server cap: {MAX_TRACKS_CAP}",
                "error": f"max_tracks ({body.max_tracks}) exceeds server limit ({MAX_TRACKS_CAP})",
                "error_type": "limit_exceeded",
                "source": None,
                "target": None,
                "steps": 0,
                "path": [],
                "stats": {},
                "request_id": request_id,
            }
            logger.warning(f"[{request_id}] LIMIT_EXCEEDED | duration={duration:.3f}s | max_tracks={body.max_tracks} > {MAX_TRACKS_CAP}")
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=error_response
            )
        
        # Determine search mode
        use_widen = body.mode == "widen"
        
        # Check compute result cache first (using actual capped values)
        result_store = get_result_store()
        cached_result = result_store.get_compute_result(
            source_id=source_id,
            target_id=target_id,
            mode=body.mode,
            max_depth=actual_max_depth,
            max_nodes=actual_max_nodes,
            max_tracks=None if use_widen else actual_max_tracks,
            include_groups=None if use_widen else _normalize_include_groups(
                body.include_groups or "album,single"
            ),
            market=body.market,
            refine=body.refine,
            ttl_seconds=cache.SONGS_TTL_SECONDS,
        )
        if cached_result is not None:
            # Return cached result
            cached_result = await _with_known_route(cached_result)
            cached_result["request_id"] = request_id
            duration = time.time() - start_time
            steps = cached_result.get("steps", 0)
            logger.info(
                f"[{request_id}] Cache HIT | duration={duration:.3f}s | source_id={source_id} | target_id={target_id} | steps={steps}"
            )
            return cached_result
        
        logger.info(f"[{request_id}] Cache MISS | source_id={source_id} | target_id={target_id}")
        
        # Fast path: Check if target is a direct neighbor
        try:
            if use_widen:
                include_groups = _normalize_include_groups("album,single")
                max_tracks = 50
            else:
                include_groups = _normalize_include_groups(
                    body.include_groups or "album,single"
                )
                max_tracks = body.max_tracks or 50
            
            source_neighbors = get_artist_neighbors(  # read in full; the search below reuses it
                source_id,
                max_tracks=FULL_TRACKS,
                include_groups=FULL_GROUPS,
                market=body.market,
                refresh_cache=False,
            )
            
            if target_id in source_neighbors:
                # Direct connection found!
                edge_info = source_neighbors[target_id]
                track_name = edge_info.get("track_name", "")
                track_id = edge_info.get("track_id", "")
                
                path = [
                    {
                        "artist_name": source_name,
                        "via_track_name": track_name,
                        "next_artist_name": target_name,
                        "track_id": track_id,
                    }
                ]
                
                duration = time.time() - start_time
                reset_stats()
                api_stats = get_stats()
                bfs_stats = {"nodes_visited": 2}
                phases_info = None
                
                result = json.loads(_format_json_output(
                    source_id=source_id,
                    source_name=source_name,
                    target_id=target_id,
                    target_name=target_name,
                    path=path,
                    stats=bfs_stats,
                    api_stats=api_stats,
                    duration=duration,
                    phases=phases_info,
                    enrich_images=True,  # Enable image enrichment for API responses
                ))
                # Cache the direct connection result (using actual capped values)
                result_store.set_compute_result(
                    source_id=source_id,
                    target_id=target_id,
                    mode=body.mode,
                    max_depth=actual_max_depth,
                    max_nodes=actual_max_nodes,
                    max_tracks=actual_max_tracks if actual_max_tracks else max_tracks,
                    include_groups=include_groups,
                    market=body.market,
                    refine=body.refine,
                    result=result,
                )
                return result
        except SpotifyRateLimited as exc:
            # Rate limited during fast path check - return error immediately
            wait_time_str = _format_wait_time(exc.retry_after_seconds)
            return JSONResponse(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                content={
                    "code": "RATE_LIMITED",
                    "message": f"Rate limited by Spotify. Please try again in {wait_time_str}.",
                    "details": "Your inputs have been preserved.",
                    "retry_after_seconds": exc.retry_after_seconds,
                    "wait_time": wait_time_str,
                    "error": f"Rate limited by Spotify: {exc}",
                    "error_type": "rate_limited",
                    "source": None,
                    "target": None,
                    "steps": 0,
                    "path": [],
                    "stats": {},
                }
            )
        except SpotifyFetchFailed as exc:
            # API error during fast path check - return error immediately
            duration = time.time() - start_time
            error_response = {
                "code": "SERVER_ERROR",
                "message": "Spotify API error",
                "details": exc.message,
                "error": f"Spotify API error: {exc.message}",
                "error_type": "spotify_api_error",
                "source": None,
                "target": None,
                "steps": 0,
                "path": [],
                "stats": {},
                "request_id": request_id,
            }
            logger.error(f"[{request_id}] SPOTIFY_ERROR | duration={duration:.3f}s | error={exc.message}")
            return JSONResponse(
                status_code=status.HTTP_502_BAD_GATEWAY,
                content=error_response
            )
        except Exception:
            # Other errors - continue with BFS
            pass
        
        # Reset stats before BFS
        reset_stats()
        
        # Run compute in thread pool to avoid blocking the event loop
        # This allows search and other async operations to run concurrently
        loop = asyncio.get_event_loop()
        
        try:
            if use_widen:
                # Progressive widening mode - run in thread pool
                path, phases_info = await loop.run_in_executor(
                    None,  # Use default executor
                    _compute_widening,
                    source_id,
                    target_id,
                    source_name,
                    target_name,
                    actual_max_depth,
                    actual_max_nodes,
                    body.market,
                    True,  # json_mode
                )
                duration = time.time() - start_time
                api_stats = get_stats()
                total_nodes = sum(phase.get("nodes_visited", 0) for phase in phases_info) if phases_info else 0
                bfs_stats = {"nodes_visited": total_nodes}
                if path is None:  # not saved, so the next search tries again
                    return JSONResponse(
                        status_code=status.HTTP_404_NOT_FOUND,
                        content={
                            "source": {"id": source_id, "name": source_name, "image_url": None},
                            "target": {"id": target_id, "name": target_name, "image_url": None},
                            "steps": 0,
                            "path": [],
                            "stats": bfs_stats,
                            "code": "NO_PATH",
                            "message": "No route found yet",
                            "error": "No route found yet",
                            "error_type": "path_not_found",
                        },
                    )
            else:
                # Fast mode - run in thread pool
                include_groups = _normalize_include_groups(
                    body.include_groups or "album,single"
                )
                max_tracks = body.max_tracks or 50
                
                path, stats = await loop.run_in_executor(
                    None,  # Use default executor
                    shortest_path,
                    source_id,
                    target_id,
                    actual_max_depth,
                    actual_max_nodes,
                    actual_max_tracks if actual_max_tracks else max_tracks,
                    include_groups,
                    body.market,
                    None,  # get_neighbors_fn
                    True,  # full_ends
                )
                duration = time.time() - start_time
                api_stats = get_stats()
                bfs_stats = stats
                phases_info = None
                
                if path is None:
                    result = json.loads(_format_json_output(
                        source_id=source_id,
                        source_name=source_name,
                        target_id=target_id,
                        target_name=target_name,
                        path=None,
                        stats=bfs_stats,
                        api_stats=api_stats,
                        duration=duration,
                        phases=phases_info,
                    ))
                    # Cache no-path result (using actual capped values)
                    result_store.set_compute_result(
                        source_id=source_id,
                        target_id=target_id,
                        mode=body.mode,
                        max_depth=actual_max_depth,
                        max_nodes=actual_max_nodes,
                        max_tracks=actual_max_tracks if actual_max_tracks else max_tracks,
                        include_groups=include_groups,
                        market=body.market,
                        refine=body.refine,
                        result=result,
                    )
                    return JSONResponse(
                        status_code=status.HTTP_404_NOT_FOUND,
                        content={
                            **result,
                            "code": "NO_PATH",
                            "message": "No route found yet",
                            "error": "No path found between artists",
                            "error_type": "path_not_found",
                        }
                    )
        except SpotifyRateLimited as exc:
            wait_time_str = _format_wait_time(exc.retry_after_seconds)
            return JSONResponse(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                content={
                    "code": "RATE_LIMITED",
                    "message": f"Rate limited by Spotify. Please try again in {wait_time_str}.",
                    "details": "Your inputs have been preserved.",
                    "retry_after_seconds": exc.retry_after_seconds,
                    "wait_time": wait_time_str,
                    "error": f"Rate limited by Spotify: {exc}",
                    "error_type": "rate_limited",
                    "source": None,
                    "target": None,
                    "steps": 0,
                    "path": [],
                    "stats": {},
                }
            )
        except SpotifyFetchFailed as exc:
            return JSONResponse(
                status_code=status.HTTP_502_BAD_GATEWAY,
                content={
                    "code": "SERVER_ERROR",
                    "message": "Spotify API error",
                    "details": exc.message,
                    "error": f"Spotify API error: {exc.message}",
                    "error_type": "spotify_api_error",
                    "source": None,
                    "target": None,
                    "steps": 0,
                    "path": [],
                    "stats": {},
                }
            )
        
        # Run subpath refinement if requested (also in thread pool to avoid blocking)
        refinement_applied = False
        if body.refine and path:
            try:
                original_length = len(path)
                refined_path, improvement_desc = await loop.run_in_executor(
                    None,  # Use default executor
                    refine_path_subpaths,
                    path,
                    source_id,
                    target_id,
                    actual_max_depth,
                    actual_max_nodes,
                    min(400, MAX_TRACKS_CAP),  # Phase 3 max_tracks for refinement, capped
                    "album,single,appears_on,compilation",  # Phase 3 include_groups
                    body.market,
                    8.0,  # time_budget_seconds
                )
                
                if len(refined_path) < original_length:
                    path = refined_path
                    refinement_applied = True
            except Exception:
                # If refinement fails, continue with original path
                # Don't fail the whole request due to refinement issues
                pass
        
        # Format and return result with image enrichment
        result = json.loads(_format_json_output(
            source_id=source_id,
            source_name=source_name,
            target_id=target_id,
            target_name=target_name,
            path=path,
            stats=bfs_stats,
            api_stats=api_stats,
            duration=duration,
            phases=phases_info,
            enrich_images=True,  # Enable image enrichment for API responses
        ))
        
        # Add refinement info to result if applied
        if refinement_applied:
            result["refinement_applied"] = True
        
        # Cache the result (using actual capped values)
        result_store.set_compute_result(
                        source_id=source_id,
                        target_id=target_id,
                        mode=body.mode,
                        max_depth=actual_max_depth,
                        max_nodes=actual_max_nodes,
                        max_tracks=None if use_widen else actual_max_tracks,
                        include_groups=None if use_widen else _normalize_include_groups(
                            body.include_groups or "album,single"
                        ),
                        market=body.market,
                        refine=body.refine,
                        result=result,
                    )
        
        _distance_tables.clear()  # this search may have saved new songs
        result = await _with_known_route(result)
        # Add request ID to result
        result["request_id"] = request_id
        
        # Log successful completion
        duration = time.time() - start_time
        api_stats = get_stats()
        api_calls = api_stats.get("api_calls", 0)
        cache_hits = api_stats.get("cache_hits", 0)
        steps = result.get("steps", 0)
        logger.info(
            f"[{request_id}] SUCCESS | duration={duration:.3f}s | steps={steps} | "
            f"api_calls={api_calls} | cache_hits={cache_hits} | nodes_visited={result.get('stats', {}).get('nodes_visited', 0)}"
        )
        
        return result
        
    except SpotifyRateLimited as exc:
        wait_time_str = _format_wait_time(exc.retry_after_seconds)
        return JSONResponse(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            content={
                "code": "RATE_LIMITED",
                "message": f"Rate limited by Spotify. Please try again in {wait_time_str}.",
                "retry_after_seconds": exc.retry_after_seconds,
                "wait_time": wait_time_str,
                "error": f"Rate limited by Spotify: {exc}",
                "error_type": "rate_limited",
                "source": None,
                "target": None,
                "steps": 0,
                "path": [],
                "stats": {},
            }
        )
    except SpotifyFetchFailed as exc:
        return JSONResponse(
            status_code=status.HTTP_502_BAD_GATEWAY,
            content={
                "error": f"Spotify API error: {exc.message}",
                "error_type": "spotify_api_error",
                "source": None,
                "target": None,
                "steps": 0,
                "path": [],
                "stats": {},
            }
        )
    except HTTPException:
        # Re-raise HTTP exceptions
        raise
    except Exception as e:
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={
                "code": "SERVER_ERROR",
                "message": "Internal server error",
                "details": str(e),
                "error": f"Internal server error: {str(e)}",
                "error_type": "internal_error",
                "source": None,
                "target": None,
                "steps": 0,
                "path": [],
                "stats": {},
            }
        )
    finally:
        # Release concurrency guards
        # Release global semaphore
        if semaphore_acquired and _global_compute_semaphore is not None:
            _global_compute_semaphore.release()
        
        # Decrement per-IP counter (use async helper since we're in an async function)
        async def _cleanup():
            async with _compute_concurrency_lock:
                _per_ip_compute_count[client_ip] -= 1
                if _per_ip_compute_count[client_ip] == 0:
                    del _per_ip_compute_count[client_ip]
        
        # We're already in an async function, so we can use await
        await _cleanup()


def run_api_server(host="127.0.0.1", port=8000, reload=False, env_file=None):
    """
    Run the FastAPI server using uvicorn.
    
    Args:
        host: Host to bind to
        port: Port to bind to
        reload: Enable auto-reload on code changes
        env_file: Optional path to .env file to load (passed to lifespan handler)
    
    Raises:
        ConfigError: If required configuration is missing (will be caught by lifespan handler).
    
    Note: Configuration initialization is handled by the lifespan context manager.
    """
    global _lifespan_env_file
    import uvicorn
    
    # Store env_file for lifespan handler to use
    _lifespan_env_file = env_file
    
    # Validate that required config exists (will be properly initialized by lifespan handler)
    try:
        test_config = init_config(env_file=env_file)
        # If successful, we know config is valid, but lifespan handler will do the real initialization
    except ConfigError as e:
        import sys
        print(f"ERROR: Configuration failed: {e}", file=sys.stderr)
        sys.exit(1)
    
    if reload:
        # For reload to work, we need to pass the module path as a string
        # This allows uvicorn to reload the module when files change
        uvicorn.run(
            "drake_number.api:app",
            host=host,
            port=port,
            reload=reload,
            reload_dirs=["src"],
        )
    else:
        # Without reload, we can pass the app instance directly
        uvicorn.run(app, host=host, port=port, reload=False)

