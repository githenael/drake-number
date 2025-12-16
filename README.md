# drake-number

**Six degrees of separation for music artists** — Find the shortest collaboration path between any two artists on Spotify (like Bacon number, but for music).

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

### Web Interface

Start the web interface for a visual, interactive experience:

```bash
# Start with default settings (localhost:5000)
drake-number web

# Use dev credentials to avoid rate limiting
drake-number web --credentials dev --env-file .env.dev

# Custom host and port
drake-number web --host 0.0.0.0 --port 8080

# Enable debug mode for development
drake-number web --debug
```

Then open your browser to `http://127.0.0.1:5000` (or your custom host/port) to use the visual interface.

**Web Interface Features:**
- **Visual Path Display**: Step-by-step visualization showing how artists connect through collaboration tracks
- **Real-time Search**: Live search with loading indicators and progress feedback
- **Comprehensive Stats**: View duration, nodes visited, API calls, and phase information
- **Search Modes**: Toggle between fast mode (default) and widen mode for thorough searches
- **Responsive Design**: Works seamlessly on desktop, tablet, and mobile devices
- **Error Handling**: Clear error messages with suggestions when searches fail
- **Modern UI**: Spotify-inspired dark theme with smooth animations

**Web Interface Architecture:**
- Built with Flask for the backend API
- Vanilla JavaScript for frontend interactivity (no framework dependencies)
- RESTful API endpoint (`/api/compute`) for programmatic access
- Reuses all CLI logic for consistency and accuracy

### Example Commands

**Find path from Taylor Swift to Drake (via Kendrick Lamar):**
```bash
# Default target is Drake
drake-number compute "Taylor Swift"

# Explicitly specify target
drake-number compute "Taylor Swift" --target "Drake"

# Find path between any two artists
drake-number compute "Kendrick Lamar" --target "Drake"
```

**Use JSON output for programmatic use:**
```bash
drake-number compute "Taylor Swift" --target "Kendrick Lamar" --json
```

**Use progressive widening for thorough search:**
```bash
drake-number compute "Aminé" --target "Drake" --widen --max-depth 6
```

**Debug commands:**
```bash
# Check if two artists directly collaborate
drake-number edge "Taylor Swift" "Kendrick Lamar"

# Find all collaboration tracks between two artists
drake-number find-collab "Taylor Swift" "Kendrick Lamar"
```

### Fast vs Widen: Search Modes Explained

The tool offers two search modes with different trade-offs:

**Fast Mode (Default)**: 
- Searches only **albums and singles** with up to **50 tracks per artist**
- Faster execution, fewer API calls, lower risk of rate limits
- Best for finding common collaboration paths
- May miss paths that require "appears_on" tracks or compilation albums

**Widen Mode (`--widen`)**:
- Progressive 3-phase search strategy:
  - **Phase 1**: Albums and singles, 50 tracks (same as fast mode)
  - **Phase 2**: Adds "appears_on" tracks, 150 tracks
  - **Phase 3**: Adds compilation albums, 400 tracks
- Each phase searches for shorter paths than the previous phase found
- Stops early if a very short path (≤2 steps) is found
- More thorough but slower, with higher API call volume
- Use when fast mode doesn't find a path or you need the shortest possible path

**When to use each:**
- Use **fast mode** for quick searches and common artists
- Use **widen mode** when fast mode returns "No path found" or you need the absolute shortest path

### Caching + Rate Limit Strategy

The tool implements a multi-layered strategy to handle Spotify's rate limits efficiently:

**SQLite Cache**: 
- Caches artist search results, track payloads, and album-track mappings
- Reduces redundant API calls when searching the same artists multiple times
- Cache entries have TTL (time-to-live) to balance freshness with efficiency
- Use `--refresh-cache` to bypass cache when needed

**Request Throttling**:
- Enforces a minimum delay between requests (default: 0.2s, configurable via `--request-delay`)
- Prevents rapid-fire requests that could trigger rate limits
- Configurable via `SPOTIFY_REQUEST_DELAY` environment variable

**Intelligent Retry**:
- Automatically retries on 429 (rate limit) responses using the `Retry-After` header
- Exponential backoff for 5xx errors and network timeouts
- Maximum 5 retries before failing gracefully
- Fails fast on very long rate limits (≥60s) to avoid long waits

**Batch Operations**:
- Fetches tracks in batches of 50 (Spotify's maximum)
- Checks cache first, only requests missing tracks
- Minimizes network round-trips

**Dual Credentials**:
- Supports separate "main" and "dev" credential sets
- Manually switch when one app is rate limited (use `--credentials dev --env-file .env.dev`)
- **Important**: Manual switching only — do not automate to avoid account bans

### Known Limitations

**Market Availability**: 
- Track availability varies by market (default: US)
- Some tracks may be unavailable in certain regions
- Use `--market` flag to specify a different market code

**Catalog Completeness**:
- Not all tracks are indexed in Spotify's catalog
- Remixes, live versions, and alternate takes may be missing
- Some collaborations might only exist on physical releases or other platforms
- "Appears_on" tracks and compilation albums may not always be complete

**Search Space Limits**:
- Very popular artists can have thousands of connections, making exhaustive searches impractical
- The tool uses `--max-nodes` (default: 20,000) and `--max-depth` (default: 6) to bound the search
- Paths longer than 6 steps may not be found even if they exist

**API Rate Limits**:
- Even with caching and throttling, very large searches can hit rate limits
- The tool will abort gracefully with clear error messages when rate limited
- Consider using cached data (`--refresh-cache=false`) or reducing `--max-tracks` if rate limited frequently

## Command Reference

- `web [--host HOST] [--port PORT]` - Start the web interface server
- `search <artist>` - Search for artists by name
- `tracks <artist>` - Show tracks for an artist
- `neighbors <artist>` - Show collaborating artists
- `compute <artist> [--target TARGET]` - Find shortest path to target artist (default: Drake)
- `edge <artist_a> <artist_b>` - Debug: Check if two artists directly collaborate
- `find-collab <artist_a> <artist_b>` - Find all collaboration tracks between two artists

See `drake-number --help` for full options and `drake-number compute --help` for compute-specific options.

## Technical Details

- **Algorithm**: Bidirectional BFS with on-the-fly graph construction
- **Language**: Python 3.9+
- **Storage**: SQLite for caching
- **API**: Spotify Web API
- **Dependencies**: `requests`, `python-dotenv`

## License

MIT
