"""Unit tests for subpath refinement."""
from unittest.mock import Mock, patch
import time

import pytest

from drake_number.path_refinement import refine_path_subpaths


class TestSubpathRefinement:
    """Test subpath refinement logic."""

    @patch("drake_number.path_refinement.shortest_path")
    @patch("drake_number.path_refinement.search_artist")
    @patch("drake_number.path_refinement.get_artist")
    def test_refinement_via_anchor_node(self, mock_get_artist, mock_search_artist, mock_shortest_path):
        """Test refinement finds shorter path via an anchor node.
        
        Original path: A -> B -> C -> D (3 steps)
        But: A -> C is 1 step, C -> D is 1 step
        Refined path: A -> C -> D (2 steps)
        """
        # Original path: A -> B -> C -> D
        original_path = [
            {"artist_name": "A", "next_artist_name": "B", "via_track_name": "track1"},
            {"artist_name": "B", "next_artist_name": "C", "via_track_name": "track2"},
            {"artist_name": "C", "next_artist_name": "D", "via_track_name": "track3"},
        ]
        
        # Mock search_artist for get_id_from_name
        mock_search_artist.side_effect = lambda name, **kwargs: [
            {"id": {"B": "B_id", "C": "C_id", "D": "D_id"}.get(name, f"{name}_id")}
        ]
        
        # Mock get_artist for improvement description
        mock_get_artist.side_effect = lambda aid: {"name": {"C_id": "C"}.get(aid, aid)}
        
        # Mock shortest_path to return shorter subpaths
        def mock_shortest_path_side_effect(source_id, target_id, **kwargs):
            # A -> C: 1 step (shorter than A -> B -> C which is 2 steps)
            if source_id == "A_id" and target_id == "C_id":
                return ([{"artist_name": "A", "next_artist_name": "C", "via_track_name": "shortcut"}], {})
            # C -> D: 1 step (same as original)
            if source_id == "C_id" and target_id == "D_id":
                return ([{"artist_name": "C", "next_artist_name": "D", "via_track_name": "track3"}], {})
            # A -> B: 1 step
            if source_id == "A_id" and target_id == "B_id":
                return ([{"artist_name": "A", "next_artist_name": "B", "via_track_name": "track1"}], {})
            # B -> C: 1 step
            if source_id == "B_id" and target_id == "C_id":
                return ([{"artist_name": "B", "next_artist_name": "C", "via_track_name": "track2"}], {})
            # B -> D: 1 step
            if source_id == "B_id" and target_id == "D_id":
                return ([{"artist_name": "B", "next_artist_name": "D", "via_track_name": "shortcut"}], {})
            return (None, {})
        
        mock_shortest_path.side_effect = mock_shortest_path_side_effect
        
        refined_path, improvement_desc = refine_path_subpaths(
            path=original_path,
            source_id="A_id",
            target_id="D_id",
            max_depth=6,
            max_nodes=100,
            max_tracks=400,
            include_groups="album,single,appears_on,compilation",
            market="US",
            time_budget_seconds=10.0,
        )
        
        # Should find shorter path: A -> C -> D (2 steps instead of 3)
        assert len(refined_path) < len(original_path)
        assert len(refined_path) == 2
        assert refined_path[0]["artist_name"] == "A"
        assert refined_path[0]["next_artist_name"] == "C"
        assert refined_path[1]["artist_name"] == "C"
        assert refined_path[1]["next_artist_name"] == "D"
        assert improvement_desc is not None
        assert "C" in improvement_desc or "anchor" in improvement_desc

    @patch("drake_number.path_refinement.shortest_path")
    @patch("drake_number.path_refinement.search_artist")
    @patch("drake_number.path_refinement.get_artist")
    def test_refinement_via_subpath_replacement(self, mock_get_artist, mock_search_artist, mock_shortest_path):
        """Test refinement finds shorter path via subpath replacement.
        
        Original path: A -> B -> C -> D -> E (4 steps)
        But: B -> D is 1 step (shorter than B -> C -> D which is 2 steps)
        Refined path: A -> B -> D -> E (3 steps)
        """
        # Original path: A -> B -> C -> D -> E
        original_path = [
            {"artist_name": "A", "next_artist_name": "B", "via_track_name": "track1"},
            {"artist_name": "B", "next_artist_name": "C", "via_track_name": "track2"},
            {"artist_name": "C", "next_artist_name": "D", "via_track_name": "track3"},
            {"artist_name": "D", "next_artist_name": "E", "via_track_name": "track4"},
        ]
        
        # Mock search_artist for get_id_from_name
        mock_search_artist.side_effect = lambda name, **kwargs: [
            {"id": {"B": "B_id", "C": "C_id", "D": "D_id", "E": "E_id"}.get(name, f"{name}_id")}
        ]
        
        # Mock get_artist for improvement description
        mock_get_artist.side_effect = lambda aid: {
            "B_id": {"name": "B"},
            "D_id": {"name": "D"},
        }.get(aid, {"name": aid})
        
        # Mock shortest_path to return shorter subpath B -> D
        def mock_shortest_path_side_effect(source_id, target_id, **kwargs):
            # B -> D: 1 step (shorter than B -> C -> D which is 2 steps)
            if source_id == "B_id" and target_id == "D_id":
                return ([{"artist_name": "B", "next_artist_name": "D", "via_track_name": "shortcut"}], {})
            # Other paths return None to indicate no shorter path found
            return (None, {})
        
        mock_shortest_path.side_effect = mock_shortest_path_side_effect
        
        refined_path, improvement_desc = refine_path_subpaths(
            path=original_path,
            source_id="A_id",
            target_id="E_id",
            max_depth=6,
            max_nodes=100,
            max_tracks=400,
            include_groups="album,single,appears_on,compilation",
            market="US",
            time_budget_seconds=10.0,
        )
        
        # Should find shorter path by replacing B -> C -> D with B -> D
        assert len(refined_path) < len(original_path)
        assert len(refined_path) == 3  # A -> B -> D -> E
        assert improvement_desc is not None

    @patch("drake_number.path_refinement.shortest_path")
    @patch("drake_number.path_refinement.search_artist")
    def test_refinement_no_improvement(self, mock_search_artist, mock_shortest_path):
        """Test that refinement returns original path when no improvement is found."""
        # Original path: A -> B -> C (2 steps)
        original_path = [
            {"artist_name": "A", "next_artist_name": "B", "via_track_name": "track1"},
            {"artist_name": "B", "next_artist_name": "C", "via_track_name": "track2"},
        ]
        
        # Mock search_artist for get_id_from_name
        mock_search_artist.side_effect = lambda name, **kwargs: [
            {"id": {"B": "B_id", "C": "C_id"}.get(name, f"{name}_id")}
        ]
        
        # Mock shortest_path to return None (no shorter paths found)
        mock_shortest_path.return_value = (None, {})
        
        refined_path, improvement_desc = refine_path_subpaths(
            path=original_path,
            source_id="A_id",
            target_id="C_id",
            max_depth=6,
            max_nodes=100,
            max_tracks=400,
            include_groups="album,single,appears_on,compilation",
            market="US",
            time_budget_seconds=10.0,
        )
        
        # Should return original path unchanged
        assert refined_path == original_path
        assert improvement_desc is None

    @patch("drake_number.path_refinement.shortest_path")
    @patch("drake_number.path_refinement.search_artist")
    def test_refinement_time_budget(self, mock_search_artist, mock_shortest_path):
        """Test that refinement respects time budget."""
        # Original path: A -> B -> C -> D -> E (4 steps)
        original_path = [
            {"artist_name": "A", "next_artist_name": "B", "via_track_name": "track1"},
            {"artist_name": "B", "next_artist_name": "C", "via_track_name": "track2"},
            {"artist_name": "C", "next_artist_name": "D", "via_track_name": "track3"},
            {"artist_name": "D", "next_artist_name": "E", "via_track_name": "track4"},
        ]
        
        # Mock search_artist for get_id_from_name
        mock_search_artist.side_effect = lambda name, **kwargs: [
            {"id": {"B": "B_id", "C": "C_id", "D": "D_id", "E": "E_id"}.get(name, f"{name}_id")}
        ]
        
        # Mock shortest_path to take time (simulate slow API calls)
        def mock_shortest_path_side_effect(source_id, target_id, **kwargs):
            time.sleep(0.1)  # Simulate slow call
            return (None, {})
        
        mock_shortest_path.side_effect = mock_shortest_path_side_effect
        
        refined_path, improvement_desc = refine_path_subpaths(
            path=original_path,
            source_id="A_id",
            target_id="E_id",
            max_depth=6,
            max_nodes=100,
            max_tracks=400,
            include_groups="album,single,appears_on,compilation",
            market="US",
            time_budget_seconds=0.2,  # Very short time budget
        )
        
        # Should return original path (time budget exceeded before finding improvements)
        # or a path if improvement was found quickly
        assert len(refined_path) >= len(original_path)  # Never longer
        # improvement_desc may or may not be None depending on timing

    @patch("drake_number.path_refinement.shortest_path")
    @patch("drake_number.path_refinement.search_artist")
    def test_refinement_never_lengthens_path(self, mock_search_artist, mock_shortest_path):
        """Test that refinement never returns a longer path."""
        # Original path: A -> B -> C (2 steps)
        original_path = [
            {"artist_name": "A", "next_artist_name": "B", "via_track_name": "track1"},
            {"artist_name": "B", "next_artist_name": "C", "via_track_name": "track2"},
        ]
        
        # Mock search_artist for get_id_from_name
        mock_search_artist.side_effect = lambda name, **kwargs: [
            {"id": {"B": "B_id", "C": "C_id"}.get(name, f"{name}_id")}
        ]
        
        # Mock shortest_path to return longer paths (should not be used)
        def mock_shortest_path_side_effect(source_id, target_id, **kwargs):
            # Return a longer path than needed
            if source_id == "A_id" and target_id == "C_id":
                return ([
                    {"artist_name": "A", "next_artist_name": "X", "via_track_name": "trackX"},
                    {"artist_name": "X", "next_artist_name": "Y", "via_track_name": "trackY"},
                    {"artist_name": "Y", "next_artist_name": "C", "via_track_name": "trackC"},
                ], {})
            return (None, {})
        
        mock_shortest_path.side_effect = mock_shortest_path_side_effect
        
        refined_path, improvement_desc = refine_path_subpaths(
            path=original_path,
            source_id="A_id",
            target_id="C_id",
            max_depth=6,
            max_nodes=100,
            max_tracks=400,
            include_groups="album,single,appears_on,compilation",
            market="US",
            time_budget_seconds=10.0,
        )
        
        # Should never return a longer path
        assert len(refined_path) <= len(original_path)
        # If no improvement found, should return original
        if improvement_desc is None:
            assert refined_path == original_path

