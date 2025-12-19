"""Unit tests for compute command direct-neighbor fast path."""
from unittest.mock import Mock, patch
import pytest

from drake_number.cli import _cmd_compute, build_parser


class TestComputeFastPath:
    """Test direct-neighbor fast path in compute command."""

    def test_fast_path_skips_bfs_when_target_is_direct_neighbor(self):
        """Test that compute returns immediately when target is a direct neighbor."""
        parser = build_parser()
        args = parser.parse_args([
            "compute", "Artist A",
            "--target", "Artist B",
            "--max-depth", "6",
        ])
        
        # Mock source artist search
        mock_source_artist = {"id": "source_id", "name": "Artist A"}
        mock_target_artist = {"id": "target_id", "name": "Artist B"}
        
        # Mock neighbors: target is a direct neighbor of source
        mock_neighbors = {
            "target_id": {
                "track_id": "track_123",
                "track_name": "Collaboration Track",
            },
            "other_neighbor_id": {
                "track_id": "track_456",
                "track_name": "Other Track",
            },
        }
        
        with patch("drake_number.cli.search_artist") as mock_search:
            # First call for source, second call for target
            mock_search.side_effect = [
                [mock_source_artist],  # Source search
                [mock_target_artist],   # Target search
            ]
            
            with patch("drake_number.cli.get_artist_neighbors") as mock_get_neighbors:
                mock_get_neighbors.return_value = mock_neighbors
                
                with patch("drake_number.cli.shortest_path") as mock_shortest_path:
                    with patch("drake_number.cli._load_credentials"):
                        with patch("drake_number.cli.set_request_delay"):
                            with patch("drake_number.cli.set_debug_http"):
                                # _resolve_target_artist uses provider.get_artist, so patch it there
                                with patch("drake_number.cli._resolve_target_artist") as mock_resolve:
                                    mock_resolve.return_value = ("target_id", "Artist B")
                                    
                                    # Should raise SystemExit(0) when fast path succeeds
                                    with pytest.raises(SystemExit) as exc_info:
                                        _cmd_compute(args)
                                    
                                    # Should exit with code 0 (success)
                                    assert exc_info.value.code == 0
                                    
                                    # Verify shortest_path was NOT called (fast path took over)
                                    mock_shortest_path.assert_not_called()
                                    
                                    # Verify get_artist_neighbors was called with correct params (fast mode defaults)
                                    mock_get_neighbors.assert_called_once()
                                    call_kwargs = mock_get_neighbors.call_args[1]
                                    assert call_kwargs["max_tracks"] == 50
                                    assert call_kwargs["include_groups"] == "album,single"
                                    assert call_kwargs["market"] == "US"
                                    assert call_kwargs["refresh_cache"] is False

    def test_fast_path_works_with_widen_mode(self):
        """Test that fast path uses Phase 1 parameters when --widen is enabled."""
        parser = build_parser()
        args = parser.parse_args([
            "compute", "Artist A",
            "--target", "Artist B",
            "--widen",
            "--max-depth", "6",
        ])
        
        mock_source_artist = {"id": "source_id", "name": "Artist A"}
        mock_target_artist = {"id": "target_id", "name": "Artist B"}
        
        mock_neighbors = {
            "target_id": {
                "track_id": "track_123",
                "track_name": "Collaboration Track",
            },
        }
        
        with patch("drake_number.cli.search_artist") as mock_search:
            mock_search.side_effect = [
                [mock_source_artist],
                [mock_target_artist],
            ]
            
            with patch("drake_number.cli.get_artist_neighbors") as mock_get_neighbors:
                mock_get_neighbors.return_value = mock_neighbors
                
                with patch("drake_number.cli._compute_widening") as mock_widening:
                    with patch("drake_number.cli._load_credentials"):
                        with patch("drake_number.cli.set_request_delay"):
                            with patch("drake_number.cli.set_debug_http"):
                                with patch("drake_number.cli._resolve_target_artist") as mock_resolve:
                                    mock_resolve.return_value = ("target_id", "Artist B")
                                    
                                    with pytest.raises(SystemExit) as exc_info:
                                        _cmd_compute(args)
                                    
                                    assert exc_info.value.code == 0
                                    
                                    # Verify widening was NOT called (fast path took over)
                                    mock_widening.assert_not_called()
                                    
                                    # Verify get_artist_neighbors was called with Phase 1 params
                                    mock_get_neighbors.assert_called_once()
                                    call_kwargs = mock_get_neighbors.call_args[1]
                                    assert call_kwargs["max_tracks"] == 50
                                    assert call_kwargs["include_groups"] == "album,single"
                                    assert call_kwargs["market"] == "US"

    def test_fast_path_falls_back_to_bfs_when_not_direct_neighbor(self):
        """Test that compute falls back to BFS when target is not a direct neighbor."""
        parser = build_parser()
        args = parser.parse_args([
            "compute", "Artist A",
            "--target", "Artist B",
            "--max-depth", "6",
        ])
        
        mock_source_artist = {"id": "source_id", "name": "Artist A"}
        mock_target_artist = {"id": "target_id", "name": "Artist B"}
        
        # Mock neighbors: target is NOT a direct neighbor
        mock_neighbors = {
            "other_neighbor_id": {
                "track_id": "track_456",
                "track_name": "Other Track",
            },
        }
        
        # Mock BFS to return a path
        mock_path = [
            {
                "artist_name": "Artist A",
                "via_track_name": "Intermediate Track",
                "next_artist_name": "Intermediate Artist",
            },
            {
                "artist_name": "Intermediate Artist",
                "via_track_name": "Final Track",
                "next_artist_name": "Artist B",
            },
        ]
        mock_stats = {"nodes_visited": 10}
        
        with patch("drake_number.cli.search_artist") as mock_search:
            mock_search.side_effect = [
                [mock_source_artist],
                [mock_target_artist],
            ]
            
            with patch("drake_number.cli.get_artist_neighbors") as mock_get_neighbors:
                mock_get_neighbors.return_value = mock_neighbors
                
                with patch("drake_number.cli.shortest_path") as mock_shortest_path:
                    mock_shortest_path.return_value = (mock_path, mock_stats)
                    
                    with patch("drake_number.cli._load_credentials"):
                        with patch("drake_number.cli.set_request_delay"):
                            with patch("drake_number.cli.set_debug_http"):
                                with patch("drake_number.cli._resolve_target_artist") as mock_resolve:
                                    mock_resolve.return_value = ("target_id", "Artist B")
                                    
                                    with pytest.raises(SystemExit) as exc_info:
                                        _cmd_compute(args)
                                    
                                    assert exc_info.value.code == 0
                                    
                                    # Verify shortest_path WAS called (fast path didn't trigger)
                                    mock_shortest_path.assert_called_once()

    def test_fast_path_handles_rate_limit_gracefully(self):
        """Test that fast path falls back to BFS when rate limited."""
        parser = build_parser()
        args = parser.parse_args([
            "compute", "Artist A",
            "--target", "Artist B",
            "--max-depth", "6",
        ])
        
        mock_source_artist = {"id": "source_id", "name": "Artist A"}
        mock_target_artist = {"id": "target_id", "name": "Artist B"}
        
        from drake_number.spotify_client import SpotifyRateLimited
        
        with patch("drake_number.cli.search_artist") as mock_search:
            mock_search.side_effect = [
                [mock_source_artist],
                [mock_target_artist],
            ]
            
            with patch("drake_number.cli.get_artist_neighbors") as mock_get_neighbors:
                # Simulate rate limit during fast path check
                mock_get_neighbors.side_effect = SpotifyRateLimited(60, "test_endpoint")
                
                with patch("drake_number.cli.shortest_path") as mock_shortest_path:
                    mock_path = [
                        {
                            "artist_name": "Artist A",
                            "via_track_name": "Track",
                            "next_artist_name": "Artist B",
                        },
                    ]
                    mock_stats = {"nodes_visited": 2}
                    mock_shortest_path.return_value = (mock_path, mock_stats)
                    
                    with patch("drake_number.cli._load_credentials"):
                        with patch("drake_number.cli.set_request_delay"):
                            with patch("drake_number.cli.set_debug_http"):
                                with patch("drake_number.cli._resolve_target_artist") as mock_resolve:
                                    mock_resolve.return_value = ("target_id", "Artist B")
                                    
                                    # Should fall back to BFS when rate limited
                                    with pytest.raises(SystemExit) as exc_info:
                                        _cmd_compute(args)
                                    
                                    # Should still succeed (BFS found a path)
                                    assert exc_info.value.code == 0
                                    
                                    # Verify shortest_path WAS called (fallback worked)
                                    mock_shortest_path.assert_called_once()

