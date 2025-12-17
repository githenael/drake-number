"""Tests for artist neighbor caching functionality."""

import json
import time
from unittest.mock import Mock, patch

import pytest

from drake_number import cache
from drake_number.spotify_client import get_artist_neighbors


class TestArtistNeighborsCache:
    """Test artist neighbor map caching."""

    def setup_method(self):
        """Set up test fixtures."""
        cache.init_cache()
        # Clear any existing cache entries for test isolation
        with cache._connect() as conn:
            cur = conn.cursor()
            cur.execute("DELETE FROM artist_neighbors")

    def test_cache_key_format(self):
        """Test that cache key includes all parameters."""
        artist_id = "artist123"
        include_groups = "album,single"
        max_tracks = 50
        market = "US"
        
        neighbors = {
            "neighbor1": {
                "track_id": "track1",
                "track_name": "Track 1",
                "cover_url": "https://example.com/cover.jpg",
                "neighbor_name": "Neighbor Artist",
                "neighbor_image": "https://example.com/image.jpg",
            }
        }
        
        cache.set_artist_neighbors_cache(
            artist_id=artist_id,
            include_groups=include_groups,
            max_tracks=max_tracks,
            market=market,
            neighbors=neighbors,
        )
        
        # Verify we can retrieve it
        cached = cache.get_artist_neighbors_cache(
            artist_id=artist_id,
            include_groups=include_groups,
            max_tracks=max_tracks,
            market=market,
        )
        
        assert cached is not None
        assert cached == neighbors

    def test_cache_key_case_insensitive_market(self):
        """Test that market is normalized to uppercase in cache key."""
        artist_id = "artist123"
        include_groups = "album,single"
        max_tracks = 50
        
        neighbors = {"neighbor1": {"track_id": "track1", "track_name": "Track 1"}}
        
        # Set with lowercase market
        cache.set_artist_neighbors_cache(
            artist_id=artist_id,
            include_groups=include_groups,
            max_tracks=max_tracks,
            market="us",
            neighbors=neighbors,
        )
        
        # Retrieve with uppercase market - should work
        cached = cache.get_artist_neighbors_cache(
            artist_id=artist_id,
            include_groups=include_groups,
            max_tracks=max_tracks,
            market="US",
        )
        
        assert cached is not None
        assert cached == neighbors

    def test_cache_ttl_expiry(self):
        """Test that cache entries expire after TTL."""
        artist_id = "artist123"
        include_groups = "album,single"
        max_tracks = 50
        market = "US"
        
        neighbors = {"neighbor1": {"track_id": "track1", "track_name": "Track 1"}}
        
        cache.set_artist_neighbors_cache(
            artist_id=artist_id,
            include_groups=include_groups,
            max_tracks=max_tracks,
            market=market,
            neighbors=neighbors,
        )
        
        # Should be cached immediately
        cached = cache.get_artist_neighbors_cache(
            artist_id=artist_id,
            include_groups=include_groups,
            max_tracks=max_tracks,
            market=market,
            ttl_seconds=1.0,  # 1 second TTL
        )
        assert cached is not None
        
        # Wait for expiry
        time.sleep(1.1)
        
        # Should be expired
        cached = cache.get_artist_neighbors_cache(
            artist_id=artist_id,
            include_groups=include_groups,
            max_tracks=max_tracks,
            market=market,
            ttl_seconds=1.0,
        )
        assert cached is None

    @patch('drake_number.spotify_client.get_artist_track_ids')
    @patch('drake_number.spotify_client.get_tracks_batch')
    @patch('drake_number.spotify_client.get_artist')
    @patch('drake_number.spotify_client._spotify_request')
    def test_get_artist_neighbors_uses_cache(self, mock_request, mock_get_artist, mock_get_tracks, mock_get_track_ids):
        """Test that get_artist_neighbors uses cache on second call."""
        artist_id = "artist123"
        
        # Mock track data
        mock_get_track_ids.return_value = ["track1", "track2"]
        mock_get_tracks.return_value = [
            {
                "track_id": "track1",
                "track_name": "Track 1",
                "album_cover_url": "https://example.com/cover1.jpg",
                "artists": [
                    {"id": artist_id, "name": "Source Artist"},
                    {"id": "neighbor1", "name": "Neighbor Artist"},
                ],
            }
        ]
        mock_get_artist.return_value = {
            "id": "neighbor1",
            "name": "Neighbor Artist",
            "image_url": "https://example.com/neighbor.jpg",
        }
        
        # First call - should make network requests
        neighbors1 = get_artist_neighbors(
            artist_id=artist_id,
            max_tracks=50,
            include_groups="album,single",
            market="US",
            refresh_cache=False,
        )
        
        # Verify network calls were made
        assert mock_get_track_ids.called
        assert mock_get_tracks.called
        
        # Reset mocks
        mock_get_track_ids.reset_mock()
        mock_get_tracks.reset_mock()
        mock_get_artist.reset_mock()
        mock_request.reset_mock()
        
        # Second call - should use cache, no network calls
        neighbors2 = get_artist_neighbors(
            artist_id=artist_id,
            max_tracks=50,
            include_groups="album,single",
            market="US",
            refresh_cache=False,
        )
        
        # Verify no network calls were made
        assert not mock_get_track_ids.called
        assert not mock_get_tracks.called
        assert not mock_get_artist.called
        assert not mock_request.called
        
        # Verify results match
        assert neighbors1 == neighbors2
        assert "neighbor1" in neighbors2
        assert neighbors2["neighbor1"]["track_id"] == "track1"

    @patch('drake_number.spotify_client.get_artist_track_ids')
    @patch('drake_number.spotify_client.get_tracks_batch')
    @patch('drake_number.spotify_client.get_artist')
    def test_get_artist_neighbors_refresh_cache(self, mock_get_artist, mock_get_tracks, mock_get_track_ids):
        """Test that refresh_cache=True bypasses cache."""
        artist_id = "artist123"
        
        # Set up initial cache
        cached_neighbors = {
            "old_neighbor": {
                "track_id": "old_track",
                "track_name": "Old Track",
            }
        }
        cache.set_artist_neighbors_cache(
            artist_id=artist_id,
            include_groups="album,single",
            max_tracks=50,
            market="US",
            neighbors=cached_neighbors,
        )
        
        # Mock new track data
        mock_get_track_ids.return_value = ["track1"]
        mock_get_tracks.return_value = [
            {
                "track_id": "track1",
                "track_name": "New Track",
                "album_cover_url": "https://example.com/cover.jpg",
                "artists": [
                    {"id": artist_id, "name": "Source Artist"},
                    {"id": "new_neighbor", "name": "New Neighbor"},
                ],
            }
        ]
        mock_get_artist.return_value = {
            "id": "new_neighbor",
            "name": "New Neighbor",
            "image_url": "https://example.com/new.jpg",
        }
        
        # Call with refresh_cache=True
        neighbors = get_artist_neighbors(
            artist_id=artist_id,
            max_tracks=50,
            include_groups="album,single",
            market="US",
            refresh_cache=True,
        )
        
        # Verify network calls were made (bypassing cache)
        assert mock_get_track_ids.called
        assert mock_get_tracks.called
        
        # Verify new neighbors were returned (not cached ones)
        assert "new_neighbor" in neighbors
        assert "old_neighbor" not in neighbors

    @patch('drake_number.spotify_client.get_artist_track_ids')
    @patch('drake_number.spotify_client.get_tracks_batch')
    @patch('drake_number.spotify_client.get_artist')
    def test_neighbor_data_enrichment(self, mock_get_artist, mock_get_tracks, mock_get_track_ids):
        """Test that neighbor data includes cover_url, neighbor_name, neighbor_image."""
        artist_id = "artist123"
        
        mock_get_track_ids.return_value = ["track1"]
        mock_get_tracks.return_value = [
            {
                "track_id": "track1",
                "track_name": "Test Track",
                "album_cover_url": "https://example.com/cover.jpg",
                "artists": [
                    {"id": artist_id, "name": "Source Artist"},
                    {"id": "neighbor1", "name": "Neighbor Name"},
                ],
            }
        ]
        mock_get_artist.return_value = {
            "id": "neighbor1",
            "name": "Neighbor Name",
            "image_url": "https://example.com/neighbor.jpg",
        }
        
        neighbors = get_artist_neighbors(
            artist_id=artist_id,
            max_tracks=50,
            include_groups="album,single",
            market="US",
            refresh_cache=True,
        )
        
        assert "neighbor1" in neighbors
        neighbor_data = neighbors["neighbor1"]
        
        # Verify all required fields are present
        assert neighbor_data["track_id"] == "track1"
        assert neighbor_data["track_name"] == "Test Track"
        assert neighbor_data["cover_url"] == "https://example.com/cover.jpg"
        assert neighbor_data["neighbor_name"] == "Neighbor Name"
        assert neighbor_data["neighbor_image"] == "https://example.com/neighbor.jpg"

