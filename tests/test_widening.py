"""Unit tests for progressive widening search logic."""
from unittest.mock import Mock, patch

import pytest

from drake_number.cli import _compute_widening


class TestProgressiveWidening:
    """Test progressive widening search phase logic."""

    @patch("drake_number.cli.shortest_path")
    @patch("drake_number.cli.reset_stats")
    @patch("drake_number.cli.get_stats")
    @patch("drake_number.cli.time.time")
    def test_phase_depth_adjustment(self, mock_time, mock_get_stats, mock_reset_stats, mock_shortest_path):
        """Test that phase depth is adjusted based on previous phase results."""
        # Mock time to return increasing values for duration calculation
        # Need 6 values: 2 per phase (start, end) for 3 phases
        mock_time.side_effect = [0.0, 1.0, 1.0, 2.0, 2.0, 3.0]
        
        # Mock stats
        mock_get_stats.return_value = {"api_calls": 10, "rate_limits": 0}
        mock_reset_stats.return_value = None

        # Phase 1: finds path of length 3
        # Phase 2: should search with max_depth = min(6, 3-1) = 2
        # Phase 3: will also run (no early stop when no path found)
        mock_shortest_path.side_effect = [
            ([{"artist_name": "A", "via_track_name": "track1", "next_artist_name": "B"},
              {"artist_name": "B", "via_track_name": "track2", "next_artist_name": "C"},
              {"artist_name": "C", "via_track_name": "track3", "next_artist_name": "D"}],
             {"nodes_visited": 50}),
            (None, {"nodes_visited": 100}),  # Phase 2 finds nothing
            (None, {"nodes_visited": 150}),  # Phase 3 finds nothing
        ]

        result = _compute_widening(
            source_id="source_id",
            target_id="target_id",
            source_name="Source",
            target_name="Target",
            max_depth=6,
            max_nodes=20000,
        )

        # Verify shortest_path was called 3 times (all phases run)
        assert mock_shortest_path.call_count == 3

        # Verify Phase 1 call
        phase1_call = mock_shortest_path.call_args_list[0]
        assert phase1_call[1]["max_depth"] == 6
        assert phase1_call[1]["max_tracks"] == 50
        assert phase1_call[1]["include_groups"] == "album,single"

        # Verify Phase 2 call - depth should be adjusted to 2 (3-1)
        phase2_call = mock_shortest_path.call_args_list[1]
        assert phase2_call[1]["max_depth"] == 2
        assert phase2_call[1]["max_tracks"] == 150
        # include_groups is normalized (sorted alphabetically)
        assert phase2_call[1]["include_groups"] == "album,appears_on,single"

        # Verify Phase 3 call - depth stays at 2 (no shorter path found)
        phase3_call = mock_shortest_path.call_args_list[2]
        assert phase3_call[1]["max_depth"] == 2
        assert phase3_call[1]["max_tracks"] == 400
        # include_groups is normalized (sorted alphabetically)
        assert phase3_call[1]["include_groups"] == "album,appears_on,compilation,single"

        # Should return the path from phase 1 (and phases_info)
        path, phases_info = result
        assert len(path) == 3
        assert len(phases_info) == 3

    @patch("drake_number.cli.shortest_path")
    @patch("drake_number.cli.reset_stats")
    @patch("drake_number.cli.get_stats")
    @patch("drake_number.cli.time.time")
    def test_early_stop_on_short_path(self, mock_time, mock_get_stats, mock_reset_stats, mock_shortest_path):
        """Test that search stops early when path length <= 2."""
        mock_time.side_effect = [0.0, 1.0]  # Only one phase
        
        mock_get_stats.return_value = {"api_calls": 5, "rate_limits": 0}
        mock_reset_stats.return_value = None

        # Phase 1: finds path of length 2 (should trigger early stop)
        mock_shortest_path.return_value = (
            [
                {"artist_name": "A", "via_track_name": "track1", "next_artist_name": "B"},
                {"artist_name": "B", "via_track_name": "track2", "next_artist_name": "C"},
            ],
            {"nodes_visited": 30},
        )

        result = _compute_widening(
            source_id="source_id",
            target_id="target_id",
            source_name="Source",
            target_name="Target",
            max_depth=6,
            max_nodes=20000,
        )

        # Should only call shortest_path once (early stop)
        assert mock_shortest_path.call_count == 1
        path, phases_info = result
        assert len(path) == 2
        assert len(phases_info) == 1

    @patch("drake_number.cli.shortest_path")
    @patch("drake_number.cli.reset_stats")
    @patch("drake_number.cli.get_stats")
    @patch("drake_number.cli.time.time")
    def test_all_three_phases(self, mock_time, mock_get_stats, mock_reset_stats, mock_shortest_path):
        """Test that all three phases run when no early stop occurs."""
        # Mock time for 3 phases
        mock_time.side_effect = [0.0, 1.0, 1.0, 2.0, 2.0, 3.0]
        
        mock_get_stats.return_value = {"api_calls": 10, "rate_limits": 0}
        mock_reset_stats.return_value = None

        # Phase 1: finds path of length 5
        # Phase 2: finds path of length 4
        # Phase 3: finds path of length 3
        mock_shortest_path.side_effect = [
            ([{"artist_name": f"A{i}", "via_track_name": f"track{i}", "next_artist_name": f"A{i+1}"}
              for i in range(5)],
             {"nodes_visited": 100}),
            ([{"artist_name": f"B{i}", "via_track_name": f"track{i}", "next_artist_name": f"B{i+1}"}
              for i in range(4)],
             {"nodes_visited": 200}),
            ([{"artist_name": f"C{i}", "via_track_name": f"track{i}", "next_artist_name": f"C{i+1}"}
              for i in range(3)],
             {"nodes_visited": 300}),
        ]

        result = _compute_widening(
            source_id="source_id",
            target_id="target_id",
            source_name="Source",
            target_name="Target",
            max_depth=6,
            max_nodes=20000,
        )

        # Should call shortest_path 3 times
        assert mock_shortest_path.call_count == 3

        # Verify phase parameters
        phase1 = mock_shortest_path.call_args_list[0]
        assert phase1[1]["max_depth"] == 6
        assert phase1[1]["max_tracks"] == 50
        assert phase1[1]["include_groups"] == "album,single"

        phase2 = mock_shortest_path.call_args_list[1]
        assert phase2[1]["max_depth"] == 4  # min(6, 5-1) = 4
        assert phase2[1]["max_tracks"] == 150
        # include_groups is normalized (sorted alphabetically)
        assert phase2[1]["include_groups"] == "album,appears_on,single"

        phase3 = mock_shortest_path.call_args_list[2]
        assert phase3[1]["max_depth"] == 3  # min(4, 4-1) = 3
        assert phase3[1]["max_tracks"] == 400
        # include_groups is normalized (sorted alphabetically)
        assert phase3[1]["include_groups"] == "album,appears_on,compilation,single"

        # Should return shortest path (length 3) and phases_info
        path, phases_info = result
        assert len(path) == 3
        assert len(phases_info) == 3

    @patch("drake_number.cli.shortest_path")
    @patch("drake_number.cli.reset_stats")
    @patch("drake_number.cli.get_stats")
    @patch("drake_number.cli.time.time")
    def test_no_path_found(self, mock_time, mock_get_stats, mock_reset_stats, mock_shortest_path):
        """Test behavior when no path is found in any phase."""
        mock_time.side_effect = [0.0, 1.0, 1.0, 2.0, 2.0, 3.0]
        
        mock_get_stats.return_value = {"api_calls": 10, "rate_limits": 0}
        mock_reset_stats.return_value = None

        # All phases return None (no path found)
        mock_shortest_path.return_value = (None, {"nodes_visited": 100})

        with pytest.raises(SystemExit) as exc_info:
            _compute_widening(
                source_id="source_id",
                target_id="target_id",
                source_name="Source",
                target_name="Target",
                max_depth=6,
                max_nodes=20000,
            )

        # Should exit with code 1
        assert exc_info.value.code == 1

        # Should have tried all 3 phases
        assert mock_shortest_path.call_count == 3

    @patch("drake_number.cli.shortest_path")
    @patch("drake_number.cli.reset_stats")
    @patch("drake_number.cli.get_stats")
    @patch("drake_number.cli.time.time")
    def test_depth_cap_below_two(self, mock_time, mock_get_stats, mock_reset_stats, mock_shortest_path):
        """Test that search stops when max_depth would be < 2."""
        mock_time.side_effect = [0.0, 1.0, 1.0, 2.0]
        
        mock_get_stats.return_value = {"api_calls": 10, "rate_limits": 0}
        mock_reset_stats.return_value = None

        # Phase 1: finds path of length 3
        # Phase 2: finds path of length 2, which would make next phase max_depth = 1 (< 2)
        mock_shortest_path.side_effect = [
            ([{"artist_name": "A", "via_track_name": "t1", "next_artist_name": "B"},
              {"artist_name": "B", "via_track_name": "t2", "next_artist_name": "C"},
              {"artist_name": "C", "via_track_name": "t3", "next_artist_name": "D"}],
             {"nodes_visited": 50}),
            ([{"artist_name": "X", "via_track_name": "t1", "next_artist_name": "Y"},
              {"artist_name": "Y", "via_track_name": "t2", "next_artist_name": "Z"}],
             {"nodes_visited": 30}),
        ]

        result = _compute_widening(
            source_id="source_id",
            target_id="target_id",
            source_name="Source",
            target_name="Target",
            max_depth=6,
            max_nodes=20000,
        )

        # Should only call shortest_path twice (stops before phase 3)
        assert mock_shortest_path.call_count == 2

        # Phase 2 should have max_depth = 2 (min(6, 3-1))
        phase2_call = mock_shortest_path.call_args_list[1]
        assert phase2_call[1]["max_depth"] == 2

        # Should return the shorter path (length 2) and phases_info
        path, phases_info = result
        assert len(path) == 2
        assert len(phases_info) == 2

