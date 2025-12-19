"""Unit tests for compute command JSON output mode."""
from unittest.mock import Mock, patch
import json
import pytest

from drake_number.cli import _cmd_compute, build_parser, _format_json_output


class TestComputeJSON:
    """Test JSON output mode for compute command."""

    def test_json_flag_exists(self):
        """Test that --json flag exists on compute command."""
        parser = build_parser()
        args = parser.parse_args(["compute", "Taylor Swift", "--json"])
        assert args.json is True

    def test_format_json_output_basic(self):
        """Test basic JSON output formatting."""
        path = [
            {
                "artist_name": "Artist A",
                "via_track_name": "Track 1",
                "next_artist_name": "Artist B",
                "track_id": "track_123",
            },
            {
                "artist_name": "Artist B",
                "via_track_name": "Track 2",
                "next_artist_name": "Artist C",
                "track_id": "track_456",
            },
        ]
        
        stats = {"nodes_visited": 10}
        api_stats = {"api_calls": 5, "rate_limits": 0}
        
        output = _format_json_output(
            source_id="source_id",
            source_name="Source Artist",
            target_id="target_id",
            target_name="Target Artist",
            path=path,
            stats=stats,
            api_stats=api_stats,
            duration=1.5,
            phases=None,
        )
        
        data = json.loads(output)
        
        assert data["source"]["id"] == "source_id"
        assert data["source"]["name"] == "Source Artist"
        assert data["target"]["id"] == "target_id"
        assert data["target"]["name"] == "Target Artist"
        assert data["steps"] == 2
        assert len(data["path"]) == 2
        assert data["path"][0]["from_artist"] == "Artist A"
        assert data["path"][0]["to_artist"] == "Artist B"
        assert data["path"][0]["track_id"] == "track_123"
        assert data["path"][0]["track_name"] == "Track 1"
        assert data["stats"]["nodes_visited"] == 10
        assert data["stats"]["api_calls"] == 5
        assert data["stats"]["duration"] == 1.5
        assert data["stats"]["phases"] == []

    def test_format_json_output_with_phases(self):
        """Test JSON output formatting with phase information."""
        path = [
            {
                "artist_name": "Artist A",
                "via_track_name": "Track 1",
                "next_artist_name": "Artist B",
                "track_id": "track_123",
            },
        ]
        
        phases = [
            {
                "name": "Phase 1",
                "include_groups": "album,single",
                "max_tracks": 50,
                "duration": 0.5,
                "nodes_visited": 5,
                "api_calls": 3,
                "rate_limits": 0,
                "path_found": True,
                "path_length": 1,
            },
        ]
        
        stats = {"nodes_visited": 5}
        api_stats = {"api_calls": 3, "rate_limits": 0}
        
        output = _format_json_output(
            source_id="source_id",
            source_name="Source Artist",
            target_id="target_id",
            target_name="Target Artist",
            path=path,
            stats=stats,
            api_stats=api_stats,
            duration=0.5,
            phases=phases,
        )
        
        data = json.loads(output)
        
        assert len(data["stats"]["phases"]) == 1
        assert data["stats"]["phases"][0]["name"] == "Phase 1"
        assert data["stats"]["phases"][0]["path_found"] is True

    def test_format_json_output_no_path(self):
        """Test JSON output formatting when no path is found."""
        stats = {"nodes_visited": 100}
        api_stats = {"api_calls": 20, "rate_limits": 0}
        
        output = _format_json_output(
            source_id="source_id",
            source_name="Source Artist",
            target_id="target_id",
            target_name="Target Artist",
            path=None,
            stats=stats,
            api_stats=api_stats,
            duration=2.0,
            phases=None,
        )
        
        data = json.loads(output)
        
        assert data["steps"] == 0
        assert data["path"] == []
        assert data["stats"]["nodes_visited"] == 100

    def test_compute_json_output_fast_mode(self):
        """Test that compute outputs JSON in fast mode."""
        parser = build_parser()
        args = parser.parse_args([
            "compute", "Artist A",
            "--target", "Artist B",
            "--json",
        ])
        
        mock_source_artist = {"id": "source_id", "name": "Artist A"}
        mock_target_artist = {"id": "target_id", "name": "Artist B"}
        
        mock_path = [
            {
                "artist_name": "Artist A",
                "via_track_name": "Track",
                "next_artist_name": "Artist B",
                "track_id": "track_123",
            },
        ]
        mock_stats = {"nodes_visited": 2}
        
        with patch("drake_number.cli.search_artist") as mock_search:
            mock_search.side_effect = [
                [mock_source_artist],
                [mock_target_artist],
            ]
            
            with patch("drake_number.cli.get_artist_neighbors") as mock_get_neighbors:
                mock_get_neighbors.return_value = {}  # No direct connection
                
                with patch("drake_number.cli.shortest_path") as mock_shortest_path:
                    mock_shortest_path.return_value = (mock_path, mock_stats)
                    
                    with patch("drake_number.cli._load_credentials"):
                        with patch("drake_number.cli.set_request_delay"):
                            with patch("drake_number.cli.set_debug_http"):
                                with patch("drake_number.cli.reset_stats"):
                                    with patch("drake_number.cli.get_stats") as mock_get_stats:
                                        mock_get_stats.return_value = {"api_calls": 5, "rate_limits": 0}
                                        
                                        with patch("drake_number.cli._resolve_target_artist") as mock_resolve:
                                            mock_resolve.return_value = ("target_id", "Artist B")
                                            
                                            with pytest.raises(SystemExit) as exc_info:
                                                _cmd_compute(args)
                                            
                                            assert exc_info.value.code == 0
                                            
                                            # Verify shortest_path was called
                                            mock_shortest_path.assert_called_once()

    def test_compute_json_output_widen_mode(self):
        """Test that compute outputs JSON in widen mode."""
        parser = build_parser()
        args = parser.parse_args([
            "compute", "Artist A",
            "--target", "Artist B",
            "--widen",
            "--json",
        ])
        
        mock_source_artist = {"id": "source_id", "name": "Artist A"}
        mock_target_artist = {"id": "target_id", "name": "Artist B"}
        
        mock_path = [
            {
                "artist_name": "Artist A",
                "via_track_name": "Track",
                "next_artist_name": "Artist B",
                "track_id": "track_123",
            },
        ]
        mock_stats = {"nodes_visited": 2}
        
        with patch("drake_number.cli.search_artist") as mock_search:
            mock_search.side_effect = [
                [mock_source_artist],
                [mock_target_artist],
            ]
            
            with patch("drake_number.cli.get_artist_neighbors") as mock_get_neighbors:
                mock_get_neighbors.return_value = {}  # No direct connection
                
                with patch("drake_number.cli._compute_widening") as mock_widening:
                    mock_phases = [
                        {
                            "name": "Phase 1",
                            "include_groups": "album,single",
                            "max_tracks": 50,
                            "duration": 0.5,
                            "nodes_visited": 2,
                            "api_calls": 3,
                            "rate_limits": 0,
                            "path_found": True,
                            "path_length": 1,
                        },
                    ]
                    mock_widening.return_value = (mock_path, mock_phases)
                    
                    with patch("drake_number.cli._load_credentials"):
                        with patch("drake_number.cli.set_request_delay"):
                            with patch("drake_number.cli.set_debug_http"):
                                with patch("drake_number.cli.reset_stats"):
                                    with patch("drake_number.cli.get_stats") as mock_get_stats:
                                        mock_get_stats.return_value = {"api_calls": 3, "rate_limits": 0}
                                        
                                        with patch("drake_number.cli._resolve_target_artist") as mock_resolve:
                                            mock_resolve.return_value = ("target_id", "Artist B")
                                            
                                            with pytest.raises(SystemExit) as exc_info:
                                                _cmd_compute(args)
                                            
                                            assert exc_info.value.code == 0
                                            
                                            # Verify widening was called with json_mode=True
                                            mock_widening.assert_called_once()
                                            call_kwargs = mock_widening.call_args[1]
                                            assert call_kwargs["json_mode"] is True

    def test_compute_json_output_direct_connection(self):
        """Test that compute outputs JSON for direct connections."""
        parser = build_parser()
        args = parser.parse_args([
            "compute", "Artist A",
            "--target", "Artist B",
            "--json",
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
                
                with patch("drake_number.cli._load_credentials"):
                    with patch("drake_number.cli.set_request_delay"):
                        with patch("drake_number.cli.set_debug_http"):
                            with patch("drake_number.cli.reset_stats"):
                                with patch("drake_number.cli.get_stats") as mock_get_stats:
                                    mock_get_stats.return_value = {"api_calls": 1, "rate_limits": 0}
                                    
                                    with patch("drake_number.cli._resolve_target_artist") as mock_resolve:
                                        mock_resolve.return_value = ("target_id", "Artist B")
                                        
                                        with pytest.raises(SystemExit) as exc_info:
                                            _cmd_compute(args)
                                        
                                        assert exc_info.value.code == 0
                                        
                                        # Verify get_artist_neighbors was called
                                        mock_get_neighbors.assert_called_once()

    def test_compute_normal_output_when_json_not_set(self):
        """Test that normal output is used when --json is not set."""
        parser = build_parser()
        args = parser.parse_args([
            "compute", "Artist A",
            "--target", "Artist B",
        ])
        
        mock_source_artist = {"id": "source_id", "name": "Artist A"}
        mock_target_artist = {"id": "target_id", "name": "Artist B"}
        
        mock_path = [
            {
                "artist_name": "Artist A",
                "via_track_name": "Track",
                "next_artist_name": "Artist B",
                "track_id": "track_123",
            },
        ]
        mock_stats = {"nodes_visited": 2}
        
        with patch("drake_number.cli.search_artist") as mock_search:
            mock_search.side_effect = [
                [mock_source_artist],
                [mock_target_artist],
            ]
            
            with patch("drake_number.cli.get_artist_neighbors") as mock_get_neighbors:
                mock_get_neighbors.return_value = {}  # No direct connection
                
                with patch("drake_number.cli.shortest_path") as mock_shortest_path:
                    mock_shortest_path.return_value = (mock_path, mock_stats)
                    
                    with patch("drake_number.cli._load_credentials"):
                        with patch("drake_number.cli.set_request_delay"):
                            with patch("drake_number.cli.set_debug_http"):
                                with patch("drake_number.cli.reset_stats"):
                                    with patch("drake_number.cli.get_stats") as mock_get_stats:
                                        mock_get_stats.return_value = {"api_calls": 5, "rate_limits": 0}
                                        
                                        with patch("drake_number.cli._resolve_target_artist") as mock_resolve:
                                            mock_resolve.return_value = ("target_id", "Artist B")
                                            
                                            with patch("builtins.print") as mock_print:
                                                with pytest.raises(SystemExit) as exc_info:
                                                    _cmd_compute(args)
                                                
                                                assert exc_info.value.code == 0
                                                
                                                # Verify normal print statements were called (not JSON)
                                                print_calls = [str(call) for call in mock_print.call_args_list]
                                                # Should have printed "Source:", "Target:", "Fast mode:", "Path found"
                                                assert any("Source:" in str(call) for call in mock_print.call_args_list)
                                                assert any("Target:" in str(call) for call in mock_print.call_args_list)

