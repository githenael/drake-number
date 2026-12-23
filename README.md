# Six Degrees of Drake

**Live demo:** https://drake-number.vercel.app

![Six Degrees of Drake finding a two-step path from Taylor Swift to Drake](docs/screenshot.png)
<sub>Screenshot from the app's offline sample-data mode.</sub>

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

## Technical Details

- **Algorithm**: Bidirectional BFS with on-the-fly graph construction
- **Language**: Python 3.9+
- **Storage**: SQLite for caching
- **API**: Spotify Web API
- **Dependencies**: `requests`, `python-dotenv`

## License

MIT
