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

- **A missing song looks the same as no song.** Reading only the artists someone picks can't prove a route is the shortest, or that there isn't one. So the app holds every collaboration MusicBrainz knows: about 745,000 artists and 1.9 million pairs.
- **That has to fit in a small server and answer at once.** It takes about 200 MB, and a typical search takes about a millisecond.
- **Names are messy.** Miley Cyrus is filed under "MILEY", many artists share a name, and people misspell them.

## Where the collaborations come from

`.github/workflows/full-data.yml` turns MusicBrainz's full database export (7 GB, CC0) into one file of about 100 MB twice a week. It checks the file against the answer key, and publishes it as a release only if it passes. The site downloads new versions by itself.

Two artists count as connected if they're credited together on a song that came out properly: it has an ISRC (the code labels give commercial releases), or it's on an official album, single or EP. DJ mixes, bootlegs and mashups don't count.

A credit isn't always a collaboration, so some credited artists are left out of a song:

- artists who are only **sampled** on it, going by MusicBrainz's notes on how songs were made
- DJs who only **remixed** the finished song (a singer's or rapper's remix counts, since it's usually a new verse)
- people who were **never alive at the same time**, or a group formed after the other artist died

A few that no rule can tell are listed in `src/drake_number/data/not_together.txt`. Visitors can report more from any song on the map.

Songs newer than the export are read from MusicBrainz's API when someone searches for the artists on them. It allows one request a second and is often busy, so nobody waits for it if there's a route to show, and a failed request never ends a search (`src/drake_number/checked.py`).

A small file that ships with the app (`src/drake_number/data/musicbrainz.json`) supplies the game, and stands in for Path finder until the full one is downloaded. `.github/workflows/musicbrainz.yml` updates it every Monday.

### How a route is found

`src/drake_number/world.py` grows a circle of collaborators around each artist, always the smaller one next, until they touch. That looks at a tiny part of the graph and still finds every shortest route.

Several routes are often equally short. The best one is picked by how likely each collaboration is: how many songs the two made together, and how well known the next artist is. A song by just two people counts for more than one of six, where some may only be credited because the whole album is. That never makes a route longer. Genres aren't used, because MusicBrainz publishes them under a non-commercial licence, and with every collaboration in memory there's no need to guess which way to look.

### How sure is an answer?

An answer is **checked** when it's the shortest route through all of MusicBrainz as of the date shown. Two artists that nothing connects get a checked answer too. "Checked" covers what MusicBrainz lists, not songs it has never heard of. An artist newer than the export may get **best so far** while their songs are read, and the page updates itself.

### Accuracy check

`src/drake_number/data/answer_key.txt` lists songs that definitely exist. From it come 200 pairs known to be one or two songs apart.

```bash
python -m drake_number.answer_key                 # this code, reading MusicBrainz
python -m drake_number.answer_key --url <API URL> # a running site
```

`.github/workflows/accuracy.yml` runs 60 of the pairs, in turn, on pull requests that change how answers are found and nightly against the live site. It fails under 90% and lists every miss. `frontend/tests/answers.smoke.spec.ts` also runs a short list of demo searches on the live site after every deploy and once a day: each has to be right, checked, and back within two seconds. Every new data file is scored on all 200 pairs. When someone finds a wrong answer, add its songs to the file.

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
