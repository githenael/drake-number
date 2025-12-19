"""Unit tests for compute command target artist resolution."""
from unittest.mock import Mock, patch

import pytest

from drake_number.cli import _resolve_target_artist, build_parser


class TestTargetArtistResolution:
    """Test target artist resolution logic."""

    def test_default_target_is_drake(self):
        """Test that default target is Drake when not specified."""
        parser = build_parser()
        args = parser.parse_args(["compute", "Taylor Swift"])
        assert args.target == "Drake"
        assert args.target_id is None

    def test_target_name_resolution(self):
        """Test that --target sets the target name correctly."""
        parser = build_parser()
        args = parser.parse_args(["compute", "Taylor Swift", "--target", "Kendrick Lamar"])
        assert args.target == "Kendrick Lamar"
        assert args.target_id is None

    def test_target_id_skips_resolution(self):
        """Test that --target-id skips name search."""
        parser = build_parser()
        args = parser.parse_args(["compute", "Taylor Swift", "--target-id", "test_id_123"])
        assert args.target_id == "test_id_123"
        # target should still default to Drake, but target_id takes precedence

    def test_resolve_target_exact_match(self):
        """Test that exact case-insensitive match is preferred."""
        mock_results = [
            {"id": "id1", "name": "Kendrick Lamar", "popularity": 50},
            {"id": "id2", "name": "Kendrick", "popularity": 80},
            {"id": "id3", "name": "KENDRICK LAMAR", "popularity": 30},
        ]

        def mock_search(name, limit, refresh_cache=False):
            return mock_results

        # Test with exact case match
        artist_id, artist_name = _resolve_target_artist(
            target_name="Kendrick Lamar",
            search_artist_fn=mock_search,
        )

        # Should prefer exact case match (id1: "Kendrick Lamar")
        assert artist_id == "id1"
        assert artist_name == "Kendrick Lamar"
        
        # Test with case-insensitive match (no exact case)
        artist_id, artist_name = _resolve_target_artist(
            target_name="kendrick lamar",
            search_artist_fn=mock_search,
        )

        # Should use first case-insensitive match (id1: "Kendrick Lamar")
        assert artist_id == "id1"
        assert artist_name == "Kendrick Lamar"

    def test_resolve_target_highest_popularity_fallback(self):
        """Test that highest popularity is used when no exact match."""
        mock_results = [
            {"id": "id1", "name": "Kendrick", "popularity": 50},
            {"id": "id2", "name": "Kendrick Smith", "popularity": 80},
            {"id": "id3", "name": "Ken", "popularity": 30},
        ]

        def mock_search(name, limit, refresh_cache=False):
            return mock_results

        artist_id, artist_name = _resolve_target_artist(
            target_name="Kendrick Lamar",
            search_artist_fn=mock_search,
        )

        # Should use highest popularity (id2: popularity 80)
        assert artist_id == "id2"
        assert artist_name == "Kendrick Smith"

    def test_resolve_target_with_id_skips_search(self):
        """Test that providing target_id skips search and uses get_artist."""
        call_count = {"count": 0}
        
        def mock_get_artist(artist_id):
            call_count["count"] += 1
            return {"id": "test_id", "name": "Test Artist"}
        
        artist_id, artist_name = _resolve_target_artist(
            target_id="test_id",
            search_artist_fn=lambda *args, **kwargs: [],
            get_artist_fn=mock_get_artist,
        )

        assert artist_id == "test_id"
        assert artist_name == "Test Artist"
        # Should not call search_artist, but should call get_artist
        assert call_count["count"] == 1

    def test_resolve_target_with_id_fallback_to_id(self):
        """Test that if get_artist fails, we fall back to using the ID as name."""
        with patch("drake_number.spotify_client.get_artist") as mock_get_artist:
            mock_get_artist.side_effect = Exception("API error")

            artist_id, artist_name = _resolve_target_artist(
                target_id="test_id",
                search_artist_fn=lambda *args, **kwargs: [],
            )

            assert artist_id == "test_id"
            assert artist_name == "test_id"  # Falls back to ID

    def test_resolve_target_no_results(self):
        """Test that empty search results raise SystemExit."""
        def mock_search(name, limit, refresh_cache=False):
            return []

        with pytest.raises(SystemExit):
            _resolve_target_artist(
                target_name="Nonexistent Artist",
                search_artist_fn=mock_search,
            )

    def test_resolve_target_defaults_to_drake(self):
        """Test that None target_name defaults to Drake."""
        mock_results = [
            {"id": "drake_id", "name": "Drake", "popularity": 100},
        ]

        def mock_search(name, limit, refresh_cache=False):
            assert name == "Drake"
            return mock_results

        artist_id, artist_name = _resolve_target_artist(
            target_name=None,
            search_artist_fn=mock_search,
        )

        assert artist_id == "drake_id"
        assert artist_name == "Drake"

