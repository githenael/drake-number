"""FastAPI backend for drake-number."""
import asyncio
from collections import OrderedDict
import os
import logging
import time
import uuid
from collections import defaultdict
from contextlib import asynccontextmanager
from typing import Any, Callable, Dict, Literal, Optional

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

from . import checked, musicbrainz
from .config import Config, ConfigError, init_config, get_config
from .graph import ArtistGraph
from . import game as game_mod
from .mock_provider import get_artist_neighbors, search_artist  # sample data
from .storage_factory import get_neighbor_store, init_storage
from .world import World


# Lifespan context manager for startup/shutdown events
@asynccontextmanager
async def lifespan(app: FastAPI):
    """Handle startup and shutdown events."""
    # Startup
    global _app_config

    try:
        _app_config = init_config(env_file=None)  # Use environment variables (Railway provides these)
    except ConfigError as e:
        logger.error(f"Configuration failed on startup: {e}")
        raise
    
    # Initialize storage (SQLite by default, memory for testing)
    init_storage(use_memory=False)
    
    if _app_config.provider != "mock":
        checked.start()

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
def visitor_address(request: Request) -> str:
    """Who is asking. Railway's proxy makes every connection, and puts the visitor's address in this header."""
    return request.headers.get("X-Real-IP") or get_remote_address(request)


limiter = Limiter(key_func=visitor_address)
app.state.limiter = limiter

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

_app_config: Optional[Config] = None
# Answers come from memory, so these only stop scripts. People in one office share an address.
SEARCH_RATE_LIMIT = "300/minute"
COMPUTE_RATE_LIMIT = "90/minute"
MAX_SEARCHES = 12  # route searches at once
MAX_SEARCHES_PER_VISITOR = 3
_searching: Dict[str, int] = defaultdict(int)  # client ip -> searches under way


# Request/Response models
class ArtistInput(BaseModel):
    """Artist input - either ID or name."""
    id: Optional[str] = Field(None, description="An id from /api/search, or the Spotify id MusicBrainz lists for the artist")
    name: Optional[str] = Field(None, description="Artist name to search for")


class ComputeRequest(BaseModel):
    """Request model for compute endpoint."""
    source: ArtistInput = Field(..., description="Source artist (ID or name required)")
    target: ArtistInput = Field(
        default_factory=lambda: ArtistInput(name="Drake"),
        description="Target artist (default: Drake)"
    )

@app.get("/api/health")
async def health(request: Request):
    """Health check endpoint."""
    request_id = getattr(request.state, "request_id", "unknown")
    logger.debug(f"[{request_id}] GET /api/health")
    return {"status": "ok", "request_id": request_id}


DRAKE_ID = "3TVXtAsR1Inumwj472S9r4"


def _is_mock() -> bool:
    try:
        return get_config().provider == "mock"
    except ConfigError:
        return False


def _world() -> World:
    """Every collaboration Path finder knows."""
    if not _is_mock():
        return checked.world()
    data = musicbrainz.Collaborations()  # the sample data, in the same shape
    for a, neighbors in _game_neighbor_maps().items():
        data.artists.setdefault(a, {"name": a, "spotify": [a], "read": None})
        for b, info in neighbors.items():
            data.artists.setdefault(b, {"name": b, "spotify": [b], "read": None})["name"] = info["neighbor_name"]
            data.pairs[musicbrainz._pair(a, b)] = {"song": info["track_name"], "recording": info["track_id"], "artists": 2}
    return World.from_collaborations(data)


def _routes(source_id: str, target_id: str) -> Optional[Dict[str, Any]]:
    """Every shortest route between two artists, drawn as a map of songs, or None."""
    w = _world()
    source, target = w.index(source_id), w.index(target_id)
    found = w.routes(source, target) if source is not None and target is not None else None
    return w.draw(found) if found else None


@app.get("/api/drake-number/{artist_id}")
async def drake_number(artist_id: str, target: str = Query(DRAKE_ID)):
    """An artist's distance to ``target`` (Drake by default), from what we know already."""
    w = await run_in_threadpool(_world)
    found = await run_in_threadpool(_routes, artist_id, target)
    return {
        "artist_id": artist_id,
        "target_id": target,
        "drake_number": found["steps"] if found else None,
        "path": found["path"] if found else None,
        "graph": {"artists": max(len(w), w.about["artists"]), "collaborations": w.about["pairs"] + w.extra_pairs,
                  "exported": w.about["exported"], "complete": w.complete},
        # Artists saved from searches, apart from the data we start with.
        "saved_artists": await run_in_threadpool(checked.saved_artists),
    }


@app.get("/api/routes")
async def routes(source: str = Query(..., max_length=64), target: str = Query(..., max_length=64)):
    """Every shortest route we know between two artists, as a map of songs. The best one is ``path``."""
    found = await run_in_threadpool(_routes, source, target)
    if not found:
        raise HTTPException(status_code=404, detail="No known route between those artists yet.")
    return found


# ----- Six Degrees game -----------------------------------------------------
_GAME_TTL_SECONDS = 600
_game_state: Dict[str, Any] = {"built_at": 0.0, "game": None}
_game_lock = asyncio.Lock()


def _game_neighbor_maps() -> Dict[str, Dict[str, Any]]:
    """The game's artists and songs: MusicBrainz only, or sample data in mock mode.

    Only the data that ships with the app, so the daily puzzle is the same for
    everyone all day, whatever people search for.
    """
    if not _is_mock():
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
    """Sample data only: check for a song between ``current_id`` and the guessed artist.

    Returns the new link (artist id/name and track) and saves it to the neighbor
    store in both directions, or returns None if there's no such song.
    """

    key = (current_id, game_mod.normalize(guess))
    if key in _verify_misses:
        return None

    def work() -> Optional[Dict[str, str]]:
        found = search_artist(guess.strip(), limit=3) or []
        exact = [a for a in found if game_mod.normalize(a.get("name", "")) == key[1]]
        candidates = [a for a in (exact or found[:1]) if a.get("id") and a["id"] != current_id]
        if not candidates:
            return None
        mine = get_artist_neighbors(current_id, include_groups=_VERIFY_GROUPS)
        for a in candidates:
            if a["id"] in mine:
                return {"artist_id": a["id"], "artist_name": a.get("name", guess), **_link(mine[a["id"]])}
        for a in candidates:  # their discography may list a song ours missed
            theirs = get_artist_neighbors(a["id"], include_groups=_VERIFY_GROUPS)
            if current_id in theirs:
                return {"artist_id": a["id"], "artist_name": a.get("name", guess), **_link(theirs[current_id])}
        return None

    def _link(info: Dict[str, Any]) -> Dict[str, str]:
        return {"track_id": info.get("track_id", ""), "track_name": info.get("track_name", ""),
                "cover_url": info.get("cover_url", "")}

    async with _verify_lock:  # one check at a time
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
    """A new collaboration was saved: rebuild the game."""
    _game_state["built_at"] = 0.0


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
        if get_config().provider != "mock":  # only sample data has more songs to find
            raise _game_error(exc)
        if run.verifications >= MAX_VERIFICATIONS_PER_RUN:
            raise _game_error(exc)
        run.verifications += 1
        import time as _time

        t0 = _time.time()
        verified = await _verify_link(exc.current_id, g.graph.name(g.graph.index_of(exc.current_id)), exc.guess)
        g.credit_time(body.run_id, _time.time() - t0)  # waiting doesn't cost the player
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


def _problem(status_code: int, code: str, message: str, **more: Any) -> JSONResponse:
    return JSONResponse(status_code=status_code, content={"code": code, "message": message, "error": message, **more})


BUSY = "MusicBrainz, where our songs come from, isn't answering right now. Please try again in a minute."


@app.get("/api/artist/{artist_id}")
async def get_artist_by_id(artist_id: str):
    """An artist's id and name."""
    try:
        found = await _artist(ArtistInput(id=artist_id))
    except Exception as exc:
        logger.warning(f"artist lookup failed for {artist_id}: {exc!r}")
        return _problem(503, "SERVER_ERROR", BUSY)
    return found or _problem(404, "ARTIST_NOT_FOUND", "MusicBrainz doesn't list that artist.")


async def _artist(asked: ArtistInput) -> Optional[Dict[str, Any]]:
    """{"id", "name", "image_url"} for an id or a name, or None if there's no such artist. Raises if we can't tell."""
    if _is_mock():
        maps = await run_in_threadpool(search_artist, asked.name, 1) if asked.name and not asked.id else None
        from . import mock_provider

        artist = maps[0] if maps else mock_provider.get_artist(asked.id) if asked.id else None
        return {"id": artist["id"], "name": artist["name"], "image_url": artist.get("image_url")} if artist else None
    reader = checked.reader()
    artist_id = asked.id
    if not artist_id:
        if reader is None:
            return None
        artist_id = await run_in_threadpool(reader.find_by_name, asked.name, LOOKUP_SECONDS, True)
        if not artist_id:
            return None
    found = await run_in_threadpool(reader.artist, artist_id, LOOKUP_SECONDS) if reader else checked.known(artist_id)
    return {**found, "image_url": None} if found else None


@app.get("/api/search")
@limiter.limit(SEARCH_RATE_LIMIT)
async def search_artists(
    request: Request,
    q: str = Query(..., max_length=120, description="What someone has typed so far"),
    limit: int = Query(8, ge=1, le=50),
):
    """Artists whose name matches: ones we know first, then MusicBrainz's own search."""
    if not q.strip():
        raise HTTPException(status_code=400, detail="Query parameter 'q' is required and cannot be empty")
    if _is_mock():
        from . import mock_provider

        return [{**a, "image_url": mock_provider.get_artist(a["id"])["image_url"], "note": ""}
                for a in search_artist(q, limit=limit)]
    reader = checked.reader()
    if reader:
        found = await run_in_threadpool(reader.search, q, limit, SEARCH_SECONDS)
    else:
        found = await run_in_threadpool(checked.search_known, q, limit)
    return [{"id": a["id"], "name": a["name"], "note": a["note"], "image_url": None} for a in found]


# Longest a request waits for MusicBrainz. Route checks carry on after that.
CHECK_SECONDS = 20.0  # when we have no route to show yet
KNOWN_SECONDS = 3.0  # when we do: show it, and let the page ask again
LOOKUP_SECONDS = 12.0
SEARCH_SECONDS = 4.0


@app.post("/api/compute", response_model=None)
@limiter.limit(COMPUTE_RATE_LIMIT)
async def compute_path(request: Request, body: ComputeRequest):
    """The shortest route we can find between two artists.

    ``coverage`` says whether the answer is settled or only the best so far. If
    its state is "checking", asking again a little later may give a better one.
    """
    for asked, which in ((body.source, "source"), (body.target, "target")):
        if not (asked.id or (asked.name or "").strip()):
            raise HTTPException(status_code=400, detail=f"Either {which}.id or {which}.name must be provided")
    visitor = visitor_address(request)
    if _searching[visitor] >= MAX_SEARCHES_PER_VISITOR or sum(_searching.values()) >= MAX_SEARCHES:
        if not _searching[visitor]:
            del _searching[visitor]
        return _problem(429, "COMPUTE_BUSY", "Too many searches at once. Please try again in a moment.")
    _searching[visitor] += 1
    try:
        return await _find_route(body, time.monotonic())
    finally:
        _searching[visitor] -= 1
        if not _searching[visitor]:
            del _searching[visitor]


async def _best(source: Dict[str, Any], target: Dict[str, Any]) -> list:
    found = await run_in_threadpool(_routes, source["id"], target["id"])
    return found["path"] if found else []


def _for_page(found: Dict[str, Any]) -> Dict[str, Any]:
    """The map of routes, without the parts the page doesn't draw."""
    return {k: v for k, v in found.items() if k not in ("path", "artists")}


async def _find_route(body: ComputeRequest, started: float) -> Any:
    try:
        source, target = await asyncio.gather(_artist(body.source), _artist(body.target))
    except Exception as exc:
        logger.warning(f"artist lookup failed: {exc!r}")
        return _problem(503, "SERVER_ERROR", BUSY)
    for found, asked in ((source, body.source), (target, body.target)):
        if not found:
            name = asked.name or "one of those artists"
            return _problem(404, "ARTIST_NOT_FOUND", f"MusicBrainz, where our songs come from, doesn't list {name}.")
    if source["id"] == target["id"]:
        return _problem(400, "SAME_ARTIST", "Those are the same artist. Pick two different ones.")

    reader = None if _is_mock() else checked.reader()
    path = await _best(source, target)
    if reader and len(path) != 1:
        check = await run_in_threadpool(reader.check, source["id"], target["id"])
        settled = path and (await run_in_threadpool(reader.coverage, source, target, len(path)))["checked"]
        if check and not settled:  # for a two-song answer, only a song together could be shorter
            event = check.direct if len(path) == 2 else check.done
            limit = KNOWN_SECONDS if path else CHECK_SECONDS
            await run_in_threadpool(event.wait, max(0.0, limit - (time.monotonic() - started)))
            path = await _best(source, target)

    result: Dict[str, Any] = {"source": source, "target": target, "steps": len(path), "path": [
        {"from_artist": step["artist_name"], "to_artist": step["next_artist_name"],
         "track_id": step.get("track_id", ""), "track_name": step.get("via_track_name", "")} for step in path]}
    if reader:
        result["coverage"] = await run_in_threadpool(reader.coverage, source, target, len(path))
    found = await run_in_threadpool(_routes, source["id"], target["id"]) if path else None
    if found and found["steps"] == len(path):
        result["routes"] = _for_page(found)  # sent along, so the page needs one request, not two
    logger.info(f"route {source['name']} -> {target['name']}: {len(path) or 'none'} "
                f"({(result.get('coverage') or {}).get('state', '-')}) in {time.monotonic() - started:.1f}s")
    if not path:
        settled = (result.get("coverage") or {}).get("checked")
        return _problem(404, "NO_PATH", "These two aren’t connected" if settled else "No route found yet", **result)
    return result


class CheckRequest(BaseModel):
    source: str = Field(..., min_length=1, max_length=120)
    target: str = Field(..., min_length=1, max_length=120)


@app.post("/api/check", response_model=None)
@limiter.limit("30/minute")
async def check_pair(request: Request, body: CheckRequest):
    """The answer for two artist names, waiting longer than a visitor would. For the accuracy check."""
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
    source, target = {"id": ids[0], "name": body.source}, {"id": ids[1], "name": body.target}
    path = await _best(source, target)
    coverage = await run_in_threadpool(reader.coverage, source, target, len(path))
    return {"steps": len(path), "path": path, "coverage": coverage}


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

