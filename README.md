# Six Degrees of Drake

**Live demo:** https://drake-number.vercel.app

![Taylor Swift is 2 songs from Drake: End Game with Future, then Tony Montana](docs/demo.png)
<sub>Recorded in the app's offline sample-data mode.</sub>

Six Degrees of Drake finds the shortest collaboration chain between any two artists, like a Bacon number for music. Every shared song is an edge in a graph, and the shortest chain is a breadth-first search over it. The data comes from [MusicBrainz](https://musicbrainz.org). The backend is Python and FastAPI with SQLite. The frontend is Next.js 14, React and TypeScript, tested with pytest, Jest and Playwright.

If Taylor Swift made a song with Kendrick Lamar, and Kendrick Lamar made one with Drake, then Taylor Swift is **2 songs** from Drake.

## Run it

```bash
pip install -e .
uvicorn drake_number.api:app          # the API, on port 8000. No keys needed.
cd frontend && npm install && npm run dev   # the site, on port 3000
```

`PROVIDER=mock` runs the API on built-in sample data. `SQLITE_PATH` says where to keep what searches find.

## Why it's hard

- **The catalog is huge and the source is slow.** MusicBrainz allows one request a second for the whole site, and a famous artist can have thousands of recordings. Reading everything isn't an option, so each request has to settle as much as possible.
- **A missing song looks the same as no song.** An answer is only as good as what was read, so the app keeps track of that and says when it isn't sure.
- **Names are messy.** Miley Cyrus is filed under "MILEY", and many artists share a name.

## Where the collaborations come from

- **A data file ships with the app** (`src/drake_number/data/musicbrainz.json`), so most answers are immediate. MusicBrainz's core data is CC0.
- **Searches fill in the rest.** Picking two artists reads what's needed about them and saves it (`src/drake_number/checked.py`).

The importer (`src/drake_number/musicbrainz.py`) starts from a list of well-known artists and works outward, reading the best-connected artists first. It makes one request a second, counts only recordings with an ISRC (the code labels give commercial releases), and keeps the plainest song for each pair.

```bash
python -m drake_number.musicbrainz --minutes 60   # picks up where it left off
```

`.github/workflows/musicbrainz.yml` runs it every Monday and opens a pull request with the new data.

### How sure is an answer?

A route of one or two songs depends only on the two chosen artists, so every search asks MusicBrainz: did these two make a song together, and does anyone have a song with each of them? The second question reads the smaller of the two catalogs, then asks for the other artist's songs with any of those people. Results are saved for two weeks. If the two are still far apart or not connected, it reads outward through the people around them.

A search shows the best route it knows within a few seconds. The check carries on in the background, and the page updates itself.

Each answer is then either **checked** or **best so far** ("at most 5 songs"). No route is never reported as final. "Checked" covers what MusicBrainz lists, not songs it has never heard of.

### Accuracy check

`src/drake_number/data/answer_key.txt` lists songs that definitely exist. From it come 200 pairs known to be one or two songs apart.

```bash
python -m drake_number.answer_key                 # this code, reading MusicBrainz
python -m drake_number.answer_key --url <API URL> # a running site
```

`.github/workflows/accuracy.yml` runs 60 of the pairs, in turn, on pull requests that change how answers are found and nightly against the live site. It fails under 90% and lists every miss. When someone finds a wrong answer, add its songs to the file.

## The game

Set `NEXT_PUBLIC_SHOW_GAME=0` when building the frontend to hide it.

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

**Shortest paths that are actually shortest.** The original search, still used by the command-line tool, is a *level-synchronous* bidirectional BFS: each round expands one whole level of the smaller frontier, then picks the meeting point with the smallest total distance. The earlier version expanded node by node and stopped at the first meeting, which returned a longer-than-necessary path on 2.6% of 1,209 random test graphs. Now it matches plain BFS on all of them (`tests/test_bfs_shortest.py`). `max_depth` is now enforced as the total path length.

**A compact in-memory graph** (`src/drake_number/graph.py`). Every collaboration we know is held in memory:

- **Interning:** each artist's id string is mapped to a dense integer once.
- **CSR adjacency:** all edges in one flat array sorted by artist, with an offsets array marking each artist's slice (no hash table per artist).
- **Symmetric edges:** if either artist's data shows the collaboration, both directions exist.

**Precomputed Drake numbers.** One single-source BFS from the target fills `dist[]` and `parent[]` arrays for every artist. A distance is then an O(1) read, and the path an O(d) walk up the parents. The tables are rebuilt only when a search finds something new.

Benchmark on a 50,000-artist synthetic network (preferential attachment, ~150K collaborations; `python scripts/bench_graph.py`):

| | Before | After |
| --- | --- | --- |
| Graph memory | 90.9 MB (dict of dicts) | 10.0 MB (CSR) |
| Nodes expanded per query | 336 (one-way BFS) | 12 (bidirectional) |
| Query time | 0.29 ms (live search) | 2.9 µs (precomputed lookup; table built once in 58 ms) |

When each expansion is a network request, nodes expanded is the cost that matters.

## Technical Details

- **Language**: Python 3.9+
- **Storage**: SQLite
- **Data**: MusicBrainz

`drake-number compute "Taylor Swift"` is the original command-line tool. It searches Spotify live with your own API keys, and the site doesn't use it.

## License

MIT

## All shortest routes, as a tree

![Both shortest routes from Taylor Swift to Drake, drawn as two lines on a transit map](docs/route-tree.png)

*Recorded on a small demo graph of real collaborations, with Path finder's search responses stubbed.*

Path finder and the game's results draw **every equally short route** the cache knows as a branching tree of songs. Each song is a node showing the artists on it, and two songs connect when they share an artist. Tap a song to highlight only the routes through it.

`GET /api/routes?source=&target=` answers from the precomputed BFS: a song u→v is on a shortest route exactly when `dist[v] == dist[u] − 1`. It walks forward from the source one level at a time, counts the routes with a DP (the count can grow exponentially, so they're never listed out), and keeps up to 8 songs per step without letting any branch dead-end.

## Browser tests

Playwright plays the game in a real browser, at desktop and phone sizes, against the real API running on mock artist data (`tests/fixtures/mock_data.json`).

```bash
pip install -e .
cd frontend && npm ci && npx playwright install chromium
npx playwright test --project=game-desktop --project=game-mobile   # starts the API and site for you
npx playwright show-report                                         # screenshots, videos and traces of failures
```

- **On every PR and push to main**, `.github/workflows/e2e.yml` runs these tests and uploads the report.
- **After each production deploy, and daily**, `.github/workflows/smoke.yml` runs read-only checks on the live site (`tests/smoke.spec.ts`), including known answers such as SZA being one step from Drake (`tests/answers.smoke.spec.ts`).
- To run the smoke checks yourself: `SMOKE_BASE_URL=https://drake-number.vercel.app npx playwright test --project=smoke`.
