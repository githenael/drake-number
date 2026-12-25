# Six Degrees of Drake

**Live demo:** https://drake-number.vercel.app

![Taylor Swift is 2 songs from Drake: End Game with Future, then Tony Montana](docs/demo.png)
<sub>Recorded in the app's offline sample-data mode.</sub>

Six Degrees of Drake finds the shortest collaboration chain between any two artists on Spotify, like a Bacon number for music. Every shared track is an edge in a graph, and a bidirectional breadth-first search runs from both artists at once, widening from albums and singles to features and compilations when a path is hard to find. The backend is Python and FastAPI on the Spotify Web API, with a SQLite cache, rate-limit backoff and a concurrency guard. The frontend is Next.js 14, React and TypeScript, tested with pytest, Jest and Playwright.


## What It Does

`drake-number` finds the shortest path between two music artists by analyzing their collaboration network on Spotify. It builds a graph where artists are connected if they appear together on the same track, then uses a bidirectional breadth-first search (BFS) algorithm to find the shortest collaboration chain.

For example, if Taylor Swift collaborated with Kendrick Lamar on a track, and Kendrick Lamar collaborated with Drake on another track, then the path from Taylor Swift to Drake would be: **Taylor Swift → Kendrick Lamar → Drake** (2 steps).

The tool handles the complexity of fetching artist data, building the collaboration graph, and finding paths efficiently while respecting Spotify's API rate limits and managing a local cache to minimize API calls.

## Why It's Hard

This problem is deceptively challenging for several reasons:

**Graph Explosion**: Popular artists can have hundreds of tracks, each potentially featuring multiple collaborators. A single artist might connect to thousands of other artists, and each of those connects to thousands more. The search space grows exponentially, making exhaustive searches impractical. The tool uses bidirectional BFS to search from both ends simultaneously, dramatically reducing the number of nodes that need to be explored.

**Rate Limits**: Spotify's Web API enforces strict rate limits (typically 300 requests per 30 seconds per app). Fetching tracks for just a few popular artists can easily exhaust this quota. The tool implements intelligent caching, request throttling, automatic retry with exponential backoff, and graceful handling of rate limit responses to maximize efficiency.

**Catalog Completeness**: Not all tracks are available in all markets, remixes and alternate versions may be missing, and some collaborations might only appear on compilation albums or as "appears_on" credits rather than main album tracks. The tool offers a progressive widening search strategy that starts with core albums and singles, then expands to include appears_on tracks and compilations if needed.

## Installation

```bash
pip install -e .
```

## Setup

Create a `.env` file with your Spotify API credentials:

```
SPOTIFY_CLIENT_ID=your_client_id
SPOTIFY_CLIENT_SECRET=your_client_secret
```

Get your credentials from the [Spotify Developer Dashboard](https://developer.spotify.com/dashboard).

## Usage

```bash
# Find path from Taylor Swift to Drake (default target)
drake-number compute "Taylor Swift"

# Find path between any two artists
drake-number compute "Taylor Swift" --target "Kendrick Lamar"

# JSON output for programmatic use
drake-number compute "Taylor Swift" --target "Kendrick Lamar" --json

# Progressive widening for thorough search
drake-number compute "Aminé" --target "Drake" --widen --max-depth 6
```

### Search Modes

**Fast Mode (Default)**: Searches albums/singles (50 tracks). Fast, efficient.

**Widen Mode (`--widen`)**: Progressive 3-phase search (50→150→400 tracks, adds appears_on/compilations). More thorough, slower.

### Credentials

Supports primary/secondary Spotify credential profiles via `SPOTIFY_PROFILE` env var:
- Primary: `SPOTIFY_CLIENT_ID_PRIMARY` / `SPOTIFY_CLIENT_SECRET_PRIMARY` (or legacy `SPOTIFY_CLIENT_ID` / `SPOTIFY_CLIENT_SECRET`)
- Secondary: `SPOTIFY_CLIENT_ID_SECONDARY` / `SPOTIFY_CLIENT_SECRET_SECONDARY`

### Limitations

Track availability varies by market. Some collaborations may be missing from Spotify's catalog. Very popular artists may exceed search bounds (`--max-depth` default: 6, `--max-nodes` default: 20,000).

## Where the collaborations come from

- **Live searches** read Spotify and save what they find.
- **[MusicBrainz](https://musicbrainz.org)** fills in the rest. A data file ships with the app (`src/drake_number/data/musicbrainz.json`), so known answers are right from the start. MusicBrainz's core data is CC0.

The importer (`src/drake_number/musicbrainz.py`) starts from a list of well-known artists and works outward, reading the best-connected artists first. It makes one request a second, counts only recordings with an ISRC (the code labels give commercial releases), and keeps the plainest song for each pair.

```bash
python -m drake_number.musicbrainz --minutes 60   # picks up where it left off
```

`.github/workflows/musicbrainz.yml` runs it every Monday and opens a pull request with the new data.

### How sure is an answer?

A route of one or two songs depends only on the two chosen artists, so every search also asks MusicBrainz (`src/drake_number/checked.py`): did these two make a song together, and does anyone have a song with each of them? The second question reads the smaller of the two catalogs, then asks for the other artist's songs with any of those people. Results are saved for two weeks.

Each answer is then either **checked** or **best so far** ("at most 5 songs"). No route is never reported as final. "Checked" covers what MusicBrainz lists, not songs it has never heard of.

### Accuracy check

`src/drake_number/data/answer_key.txt` lists songs that definitely exist. From it come 200 pairs known to be one or two songs apart.

```bash
python -m drake_number.answer_key                 # this code, reading MusicBrainz
python -m drake_number.answer_key --url <API URL> # a running site
```

`.github/workflows/accuracy.yml` runs 60 of the pairs, in turn, on pull requests that change how answers are found and nightly against the live site. It fails under 90% and lists every miss. It never calls Spotify. When someone finds a wrong answer, add its songs to the file.

## The game

The game uses only MusicBrainz data, because Spotify's developer policy doesn't allow games built on theirs. Set `NEXT_PUBLIC_SHOW_GAME=0` when building the frontend to hide it.

The daily puzzle draws from the well-known artists whose full catalogs the importer has read, so the names are recognizable and the links are real.

![Playing the game: one step into a route from Taylor Swift to Stevie Wonder](docs/game.png)
<sub>Recorded in sample-data mode.</sub>

The **Game** tab turns the graph into a race. You get two artists, a daily puzzle everyone shares or two you pick, and 90 seconds to connect them. Each turn you name an artist who made a song with the last one in your chain.

- **Scoring:** reaching the target is worth 1,000. Each hop over par (the true shortest path) costs 200. Unused time is worth up to 300. Each song adds up to 100 for rarity (based on how connected its artists are), so a deeper cut scores more.
- **Results:** at the end you see your chain next to the shortest one, plus a share card (🟢🟢🟢 3 steps (best 3) · 47s left · 1,392 pts).
- **Daily puzzle:** picked deterministically from the date (a SHA-256 seeds the RNG), from well-connected artists 2–4 hops apart. No storage needed, and everyone gets the same pair.
- **Server-side rules:** each guess is checked against the current artist's collaborators (one CSR slice, then a binary search to confirm the edge). The server keeps the clock and the chain, so neither the time limit nor the score can be faked. Runs live in a bounded LRU (`OrderedDict`), and autocomplete is a binary search into a sorted list of normalized names.

Logic: `src/drake_number/game.py` (pure, tested with a fake clock in `tests/test_game.py`). API: `POST /api/game/start | guess | undo | finish`, `GET /api/game/suggest?q=`.

## Data structures and design decisions

**Shortest paths that are actually shortest.** The search is a *level-synchronous* bidirectional BFS: each round expands one whole level of the smaller frontier, then picks the meeting point with the smallest total distance. The earlier version expanded node by node and stopped at the first meeting, which returned a longer-than-necessary path on 2.6% of 1,209 random test graphs. Now it matches plain BFS on all of them (`tests/test_bfs_shortest.py`). `max_depth` is now enforced as the total path length.

**A compact in-memory graph** (`src/drake_number/graph.py`). Every collaboration already in the cache can be loaded into memory:

- **Interning:** each 22-character Spotify id is mapped to a dense integer once.
- **CSR adjacency:** all edges in one flat array sorted by artist, with an offsets array marking each artist's slice (no hash table per artist).
- **Symmetric edges:** if either artist's cached data shows the collaboration, both directions exist.

**Precomputed Drake numbers.** One single-source BFS from Drake fills `dist[]` and `parent[]` arrays for every cached artist. `GET /api/drake-number/{artist_id}` is then an O(1) read plus an O(d) parent walk for the path, with no Spotify calls. The table rebuilds from the cache every 10 minutes. The trade-off is that it only knows artists the cache has reached, so a miss falls back to the live search.

Benchmark on a 50,000-artist synthetic network (preferential attachment, ~150K collaborations; `python scripts/bench_graph.py`):

| | Before | After |
| --- | --- | --- |
| Graph memory | 90.9 MB (dict of dicts) | 10.0 MB (CSR) |
| Nodes expanded per query | 336 (one-way BFS) | 12 (bidirectional) |
| Query time | 0.29 ms (live search) | 2.9 µs (precomputed lookup; table built once in 58 ms) |

Against the real API, nodes expanded is the cost that matters: each expansion is several Spotify requests.

## Technical Details

- **Algorithm**: Bidirectional BFS with on-the-fly graph construction
- **Language**: Python 3.9+
- **Storage**: SQLite for caching
- **API**: Spotify Web API
- **Dependencies**: `requests`, `python-dotenv`

## License

MIT

## All shortest routes, as a tree

![Both shortest routes from Taylor Swift to Drake, drawn as two lines on a transit map](docs/route-tree.png)

*Recorded on a small demo graph of real collaborations, with Path finder's search responses stubbed.*

Path finder and the game's results draw **every equally short route** the cache knows as a branching tree of songs. Each song is a node showing the artists on it, and two songs connect when they share an artist. Tap a song to highlight only the routes through it.

`GET /api/routes?source=&target=` answers from the precomputed BFS: a song u→v is on a shortest route exactly when `dist[v] == dist[u] − 1`. It walks forward from the source one level at a time, counts the routes with a DP (the count can grow exponentially, so they're never listed out), and keeps up to 8 songs per step without letting any branch dead-end.

## Browser tests

Playwright plays the game in a real browser, at desktop and phone sizes, against the real API running on mock artist data (`tests/fixtures/mock_data.json`). No Spotify calls.

```bash
pip install -e .
cd frontend && npm ci && npx playwright install chromium
npx playwright test --project=game-desktop --project=game-mobile   # starts the API and site for you
npx playwright show-report                                         # screenshots, videos and traces of failures
```

- **On every PR and push to main**, `.github/workflows/e2e.yml` runs these tests and uploads the report.
- **After each production deploy, and daily**, `.github/workflows/smoke.yml` runs read-only checks on the live site (`tests/smoke.spec.ts`), including known answers such as SZA being one step from Drake (`tests/answers.smoke.spec.ts`).
- To run the smoke checks yourself: `SMOKE_BASE_URL=https://drake-number.vercel.app npx playwright test --project=smoke`.
