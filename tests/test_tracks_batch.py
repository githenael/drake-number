"""Unit tests for batch track fetching with cache."""
from unittest.mock import Mock, patch

import pytest

from drake_number.spotify_client import get_tracks_batch


class TestTracksBatchCache:
    """Test batch track fetching with cache-first logic."""

    @patch("drake_number.spotify_client._auth_headers")
    @patch("drake_number.spotify_client._spotify_request")
    @patch("drake_number.spotify_client.cache")
    def test_cache_first_only_fetches_missing(self, mock_cache, mock_spotify_request, mock_auth_headers):
        """Test that get_tracks_batch only fetches missing tracks from cache."""
        # Generate 100 track IDs
        all_track_ids = [f"track_{i:03d}" for i in range(100)]
        
        # Seed cache with first 80 tracks
        cached_tracks = {}
        for i in range(80):
            track_id = all_track_ids[i]
            cached_track = {
                "track_id": track_id,
                "track_name": f"Track {i}",
                "artists": [{"id": f"artist_{i}", "name": f"Artist {i}"}],
            }
            cached_tracks[track_id] = cached_track

        # Mock cache.get_track_payload to return cached tracks for first 80, None for last 20
        def mock_get_track_payload(track_id):
            return cached_tracks.get(track_id)

        mock_cache.get_track_payload.side_effect = mock_get_track_payload
        mock_auth_headers.return_value = {"Authorization": "Bearer test_token"}

        # Mock the API response for the 20 missing tracks
        missing_track_ids = all_track_ids[80:]
        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "tracks": [
                {
                    "id": track_id,
                    "name": f"Track {i + 80}",
                    "artists": [{"id": f"artist_{i + 80}", "name": f"Artist {i + 80}"}],
                }
                for i, track_id in enumerate(missing_track_ids)
            ]
        }
        mock_spotify_request.return_value = mock_response

        # Call get_tracks_batch with all 100 track IDs
        result = get_tracks_batch(all_track_ids)

        # Verify cache.get_track_payload was called for all 100 tracks
        assert mock_cache.get_track_payload.call_count == 100

        # Verify only 1 batch request was made (for 20 missing tracks)
        assert mock_spotify_request.call_count == 1

        # Verify the batch request was for the 20 missing tracks
        call_args = mock_spotify_request.call_args
        assert call_args[0][0] == "GET"  # method
        assert "tracks" in call_args[0][1]  # URL contains "tracks"
        
        # Check params contain the 20 missing track IDs
        params = call_args[1]["params"]
        requested_ids = params["ids"].split(",")
        assert len(requested_ids) == 20
        assert set(requested_ids) == set(missing_track_ids)

        # Verify cache.set_track_payloads_batch was called once for the 20 fetched tracks
        # (We now batch writes for better performance)
        assert mock_cache.set_track_payloads_batch.call_count == 1
        # Verify the batch contained 20 tracks
        call_args = mock_cache.set_track_payloads_batch.call_args
        batch_payloads = call_args[0][0]  # First positional argument
        assert len(batch_payloads) == 20
        assert set(batch_payloads.keys()) == set(missing_track_ids)

        # Verify all 100 tracks are returned
        assert len(result) == 100

        # Verify first 80 are from cache (check a few)
        assert result[0]["track_id"] == "track_000"
        assert result[0]["track_name"] == "Track 0"
        assert result[79]["track_id"] == "track_079"

        # Verify last 20 are from API (check a few)
        assert result[80]["track_id"] == "track_080"
        assert result[80]["track_name"] == "Track 80"
        assert result[99]["track_id"] == "track_099"

    @patch("drake_number.spotify_client._auth_headers")
    @patch("drake_number.spotify_client._spotify_request")
    @patch("drake_number.spotify_client.cache")
    def test_all_cached_no_network_call(self, mock_cache, mock_spotify_request, mock_auth_headers):
        """Test that when all tracks are cached, no network call is made."""
        # Generate 100 track IDs
        all_track_ids = [f"track_{i:03d}" for i in range(100)]
        
        # Seed cache with all 100 tracks
        cached_tracks = {}
        for i in range(100):
            track_id = all_track_ids[i]
            cached_track = {
                "track_id": track_id,
                "track_name": f"Track {i}",
                "artists": [{"id": f"artist_{i}", "name": f"Artist {i}"}],
            }
            cached_tracks[track_id] = cached_track

        # Mock cache.get_track_payload to return all cached tracks
        def mock_get_track_payload(track_id):
            return cached_tracks.get(track_id)

        mock_cache.get_track_payload.side_effect = mock_get_track_payload
        mock_auth_headers.return_value = {"Authorization": "Bearer test_token"}

        # Call get_tracks_batch with all 100 track IDs
        result = get_tracks_batch(all_track_ids)

        # Verify cache.get_track_payload was called for all 100 tracks
        assert mock_cache.get_track_payload.call_count == 100

        # Verify NO network request was made
        assert mock_spotify_request.call_count == 0

        # Verify cache.set_track_payload was NOT called (nothing to cache)
        assert mock_cache.set_track_payload.call_count == 0

        # Verify all 100 tracks are returned
        assert len(result) == 100

    @patch("drake_number.spotify_client._auth_headers")
    @patch("drake_number.spotify_client._spotify_request")
    @patch("drake_number.spotify_client.cache")
    def test_batch_splits_large_missing_sets(self, mock_cache, mock_spotify_request, mock_auth_headers):
        """Test that missing tracks are split into batches of 50."""
        # Generate 150 track IDs
        all_track_ids = [f"track_{i:03d}" for i in range(150)]
        
        # Seed cache with first 50 tracks
        cached_tracks = {}
        for i in range(50):
            track_id = all_track_ids[i]
            cached_track = {
                "track_id": track_id,
                "track_name": f"Track {i}",
                "artists": [{"id": f"artist_{i}", "name": f"Artist {i}"}],
            }
            cached_tracks[track_id] = cached_track

        # Mock cache.get_track_payload
        def mock_get_track_payload(track_id):
            return cached_tracks.get(track_id)

        mock_cache.get_track_payload.side_effect = mock_get_track_payload
        mock_auth_headers.return_value = {"Authorization": "Bearer test_token"}

        # Mock API responses (will be called twice: 50 + 50)
        missing_track_ids = all_track_ids[50:]
        
        def mock_spotify_response(*args, **kwargs):
            params = kwargs.get("params", {})
            requested_ids = params.get("ids", "").split(",")
            
            mock_response = Mock()
            mock_response.status_code = 200
            mock_response.json.return_value = {
                "tracks": [
                    {
                        "id": track_id,
                        "name": f"Track {all_track_ids.index(track_id)}",
                        "artists": [{"id": f"artist_{all_track_ids.index(track_id)}", "name": f"Artist {all_track_ids.index(track_id)}"}],
                    }
                    for track_id in requested_ids
                ]
            }
            return mock_response

        mock_spotify_request.side_effect = mock_spotify_response

        # Call get_tracks_batch with all 150 track IDs
        result = get_tracks_batch(all_track_ids)

        # Verify 2 batch requests were made (100 missing tracks = 2 batches of 50)
        assert mock_spotify_request.call_count == 2

        # Verify first batch has 50 tracks
        first_call_params = mock_spotify_request.call_args_list[0][1]["params"]
        assert len(first_call_params["ids"].split(",")) == 50

        # Verify second batch has 50 tracks
        second_call_params = mock_spotify_request.call_args_list[1][1]["params"]
        assert len(second_call_params["ids"].split(",")) == 50

        # Verify all 150 tracks are returned
        assert len(result) == 150

