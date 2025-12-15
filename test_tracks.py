#!/usr/bin/env python3
"""Quick test script to verify compilation tracks are being fetched."""
import os
import sys
from dotenv import load_dotenv

# Add src to path or use installed package
try:
    from drake_number.spotify_client import get_artist_track_ids, get_tracks_batch, get_artist_album_ids
except ImportError:
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), 'src'))
    from drake_number.spotify_client import get_artist_track_ids, get_tracks_batch, get_artist_album_ids

load_dotenv()

# Test with a prolific artist
artist_id = "1Xyo4u8uXC1ZmMpatF05PJ"  # The Weeknd
print(f"Testing artist: The Weeknd (id: {artist_id})")
print("=" * 60)

# Get albums (should include compilations now)
print("\n1. Fetching album IDs (should include compilations)...")
album_ids = get_artist_album_ids(artist_id, include_groups="album,single,appears_on,compilation")
print(f"   Total albums found: {len(album_ids)}")

# Get tracks
print("\n2. Fetching track IDs (max 200)...")
track_ids = get_artist_track_ids(artist_id, max_tracks=200)
print(f"   Total tracks found: {len(track_ids)}")

# Fetch some track details to see if compilations appear
print("\n3. Fetching track details (first 10)...")
tracks = get_tracks_batch(track_ids[:10])
for i, track in enumerate(tracks, 1):
    track_name = track.get("track_name", "Unknown")
    artists = [a.get("name", "Unknown") for a in track.get("artists", [])]
    print(f"   {i}. {track_name} - {', '.join(artists)}")

print("\n" + "=" * 60)
print("If compilation tracks are included, you should see more tracks")
print("than before. Check the total count above.")

