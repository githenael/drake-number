# drake-number
Six degrees of separation for music artists (Bacon number but for music)

## Overview

`drake-number` finds the shortest collaboration path between any two music artists on Spotify. It builds a graph of artist collaborations based on shared tracks and uses bidirectional BFS to find the shortest path.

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

## Usage

### Basic Examples

**Find path from one artist to another:**
```bash
# Default target is Drake
drake-number compute "Taylor Swift"

# Specify a different target
drake-number compute "Taylor Swift" --target "Kendrick Lamar"

# Find path between any two artists
drake-number compute "Kendrick Lamar" --target "Drake"
```

**Use progressive widening search:**
```bash
drake-number compute "Aminé" --widen --max-depth 6
```

**Use dev credentials when main app is rate limited:**
```bash
drake-number compute "SZA" --credentials dev --env-file .env.dev
```

### Command Reference

- `search <artist>` - Search for artists by name
- `tracks <artist>` - Show tracks for an artist
- `neighbors <artist>` - Show collaborating artists
- `compute <artist> [--target TARGET]` - Find shortest path to target artist

See `drake-number --help` for full options.
