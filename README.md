# Six Degrees of Drake

**Live demo:** https://drake-number.vercel.app

![Every shortest route from The Beatles to Drake, drawn as lines on a transit map](docs/demo.png)

Six Degrees of Drake finds the shortest chain of songs between any two artists, like a Bacon number for music. If Taylor Swift made a song with Future, and Future made one with Drake, then Taylor Swift is **2 songs** from Drake.

It searches every collaboration in [MusicBrainz](https://musicbrainz.org), about 734,000 artists and 1.9 million pairs, in about a millisecond. There's also a daily game: connect two artists yourself in 90 seconds.

Python and FastAPI on Railway. Next.js, React and TypeScript on Vercel. No database server and no graph library.

## Run it

```bash
pip install -e .
uvicorn drake_number.api:app                # the API, on port 8000. No keys needed.
cd frontend && npm install && npm run dev   # the site, on port 3000
```

`PROVIDER=mock` runs the API on a few sample artists, offline. `SQLITE_PATH` says where to keep what searches find.

## Why it's hard

- **A missing song looks the same as no song.** Reading only the artists someone picks can't prove a route is the shortest, or that there isn't one. So the app holds every collaboration MusicBrainz knows.
- **That has to fit in a small server and answer at once.** All of it takes about 180 MB.
- **A credit isn't always a collaboration.** Samples, mashups and DJ remixes credit people who never met.
- **Names are messy.** Miley Cyrus is filed under "MILEY", many artists share a name, and people misspell them.

## How it works

```
MusicBrainz export (7 GB, twice a week)
        |   full_data.py, in GitHub Actions
        v
one 95 MB file  --->  checked against known answers  --->  published as a release
                                                                  |
                                                                  v
browser  --->  Next.js (Vercel)  --->  FastAPI (Railway), with the whole graph in memory
```

| | |
| --- | --- |
| `full_data.py` | Turns the export into one file, and decides what counts as a collaboration |
| `world.py` | Holds the graph in memory, finds routes, and finds artists by name |
| `checked.py` | Keeps the data current, and reads songs newer than the export |
| `game.py` | The game's rules |
| `puzzles.py` | The daily puzzles, and the script that makes more |
| `api.py` | The web API |
| `answer_key.py` | Scores the site against songs known to exist |

### The graph in memory

Artists and songs are numbered. All edges sit in flat arrays sorted by artist, with an array saying where each artist's part starts (compressed sparse rows). Names are one long string with an array of positions. Finding whether two artists share a song is a binary search in one artist's part.

### Finding a route

`world.py` grows a circle of collaborators around each artist, always the smaller one next, until they touch. It finishes a whole level before comparing, so the result is the shortest route, and every other route of that length comes out of the same search. The number of routes can grow exponentially, so they're counted while walking back over the levels, never listed one by one. Tests compare it with a plain search over every route on random graphs.

Several routes are often equally short. The one shown first is picked by how closely each pair worked together, and how well known the next artist is. A song by just two people counts for more than one of six. That never makes a route longer.

### The strongest route

The shortest route can hang on one guest spot. **Strongest** looks for the route whose artists have worked together the most, even if it takes more songs. Each step costs `1 + 1 / songs together`, where a duet counts as one song and a song by five as a quarter, and remixes and live versions of a song don't count again. So one duet costs 2, and two steps between regular partners cost about the same.

With different costs, a breadth-first search no longer gives the right answer, so this is Dijkstra's algorithm from both ends. The shortest route's cost is the first one to beat, which rules out most of the graph. It typically takes about 6 ms, and up to a few seconds for the longest, most obscure routes, so the page asks for it after the answer is on screen. Tests compare it with Bellman-Ford on random graphs.

### Measured on the real data

`python benchmarks/real_data.py collaborations.zip`

| | Simple version | This site |
| --- | --- | --- |
| Memory for the graph | 530 MB (Python dictionaries) | 39 MB (flat arrays), **13x less** |
| Typical search between two well-known artists | 32 ms (from one end) | 0.8 ms (from both ends), **about 40x faster** |
| Slowest of 200 searches | 881 ms | 9 ms |

Both searches gave the same distance for all 200 pairs.

<details>
<summary>The first version's benchmark</summary>

The first version searched an artist at a time and was measured on a synthetic network of 50,000 artists. `benchmarks/first_design.py` keeps that code so its numbers can be reproduced. They depend on the Python version. The live site no longer uses a precomputed table: with every artist as a possible target, there's nothing single to precompute, and a search is fast enough.

| | Before | After |
| --- | --- | --- |
| Graph memory | 90.9 MB (dict of dicts) | 10.0 MB (flat arrays) |
| Query time | 0.29 ms (live search) | 2.9 µs (precomputed distances to one artist) |

</details>

## What counts as a collaboration

Two artists are connected if they're credited together on a song that came out properly: it has an ISRC (the code labels give commercial releases), or it's on an official album, single or EP. Some credited artists are left out:

- **mashups, bootlegs and DJ mixes**
- artists who are only **sampled**, going by MusicBrainz's notes on how songs were made
- DJs who only **remixed** the finished song (a singer's or rapper's remix counts, since it's usually a new verse)
- people who were **never alive at the same time**

A few that no rule can tell are listed by hand in `data/not_together.txt`. Visitors can report more from any song on the map. Samples that MusicBrainz hasn't noted can still slip through.

Genres would be a natural hint for picking routes, but MusicBrainz publishes them under a non-commercial licence, so they aren't used. The rest is CC0.

## How sure is an answer?

An answer is **checked** when it's the shortest route through all of MusicBrainz as of the date shown. Two artists that nothing connects get a checked answer too. "Checked" covers what MusicBrainz lists, not songs it has never heard of.

Songs newer than the export are read from MusicBrainz's API when someone searches for the artists on them. It allows one request a second and is often busy, so nobody waits for it if there's a route to show, and a failed request never ends a search.

**Accuracy checks:**

- `data/answer_key.txt` lists songs that definitely exist. From it come 200 pairs known to be one or two songs apart. Every new data file must get at least 95% of them right, connect 17 demo pairs, leave out 10 known false links and keep 7 real ones a rule could wrongly drop, or it isn't published.
- `accuracy.yml` scores 60 of the pairs against the live site every night.
- `smoke.yml` runs a few demo searches on the live site after each deploy and every day. Each has to be right, checked, and back within two seconds.

## The game

![A finished game: a player's route next to the best ones](docs/game.png)

Every day there's a new pair of artists, the same for everyone, and 90 seconds to connect them. The last 30 days' puzzles stay open to play. Each turn you name an artist who made a song with the last one in your chain. It uses the same data as the rest of the site, so any real collaboration MusicBrainz lists counts.

- **Scoring:** reaching the target is worth 1,000. Each song over the shortest route costs 200. Unused time is worth up to 300. Each step adds up to 100 for lesser-known artists.
- **Daily puzzles:** the pairs are written ahead of time in `data/puzzles.txt`, so a past puzzle never changes when new songs come in. `puzzles.py` makes them from a hand-picked list of artists: two different scenes, 2 to 4 songs apart, more than one way there, well-known names along the likeliest route, and nobody back within three weeks. If two artists have made a song together by the time their day comes, the date picks another pair.
- **Fair play:** the server keeps the clock and the chain and checks every guess, so neither the time nor the score can be faked.

## Tests

```bash
pip install -e ".[dev]" && pytest          # the API and the search
cd frontend && npm run test:component       # components
npx playwright install chromium && npx playwright test   # the site and the game in a real browser, at desktop and phone sizes
```

All of them run on every pull request.

## License

MIT
