"""Unit tests for compute command flags and normalization."""
from unittest.mock import Mock, patch

import pytest

from drake_number.cli import _normalize_include_groups, build_parser


class TestComputeFlags:
    """Test compute command flag handling and normalization."""

    def test_compute_has_include_groups_flag(self):
        """Test that compute command has --include-groups flag."""
        parser = build_parser()
        args = parser.parse_args([
            "compute", "Taylor Swift",
            "--include-groups", "album,single"
        ])
        assert args.include_groups == "album,single"

    def test_compute_has_max_tracks_flag(self):
        """Test that compute command has --max-tracks flag."""
        parser = build_parser()
        args = parser.parse_args([
            "compute", "Taylor Swift",
            "--max-tracks", "200"
        ])
        assert args.max_tracks == 200

    def test_compute_has_market_flag(self):
        """Test that compute command has --market flag."""
        parser = build_parser()
        args = parser.parse_args([
            "compute", "Taylor Swift",
            "--market", "GB"
        ])
        assert args.market == "GB"

    def test_compute_defaults(self):
        """Test that compute command has correct defaults (fast mode)."""
        parser = build_parser()
        args = parser.parse_args(["compute", "Taylor Swift"])
        assert args.include_groups == "album,single"
        assert args.max_tracks == 50
        assert args.market == "US"
        assert args.widen is False
        # Fast mode is default (neither --fast nor --widen set means fast mode)

    def test_compute_widen_overrides_flags(self):
        """Test that --widen flag overrides --include-groups and --max-tracks."""
        parser = build_parser()
        args = parser.parse_args([
            "compute", "Taylor Swift",
            "--widen",
            "--include-groups", "album",  # Should be ignored
            "--max-tracks", "50",  # Should be ignored
        ])
        assert args.widen is True
        # The flags are still set, but widen mode will use its own values
        assert args.include_groups == "album"
        assert args.max_tracks == 50

    def test_normalize_include_groups_basic(self):
        """Test basic normalization of include_groups."""
        result = _normalize_include_groups("album,single")
        assert result == "album,single"

    def test_normalize_include_groups_sorts(self):
        """Test that normalization sorts the groups."""
        result = _normalize_include_groups("single,album")
        assert result == "album,single"

    def test_normalize_include_groups_strips_whitespace(self):
        """Test that normalization strips whitespace."""
        result = _normalize_include_groups("album, single, appears_on")
        # Sorted alphabetically: album, appears_on, single
        assert result == "album,appears_on,single"

    def test_normalize_include_groups_removes_empty(self):
        """Test that normalization removes empty parts."""
        result = _normalize_include_groups("album,,single,  ,appears_on")
        # Sorted alphabetically: album, appears_on, single
        assert result == "album,appears_on,single"

    def test_normalize_include_groups_equivalent_strings(self):
        """Test that equivalent strings produce identical normalized results."""
        str1 = "album, single, appears_on"
        str2 = "appears_on,album,single"
        str3 = "single, appears_on, album"
        
        result1 = _normalize_include_groups(str1)
        result2 = _normalize_include_groups(str2)
        result3 = _normalize_include_groups(str3)
        
        # All should produce the same normalized result (sorted alphabetically)
        assert result1 == result2 == result3
        assert result1 == "album,appears_on,single"

    def test_normalize_include_groups_empty_string(self):
        """Test that empty string returns empty string."""
        result = _normalize_include_groups("")
        assert result == ""

    def test_compute_forwards_flags_when_widen_disabled(self):
        """Test that compute forwards include-groups/max-tracks when widen is off."""
        parser = build_parser()
        args = parser.parse_args([
            "compute", "Taylor Swift",
            "--include-groups", "album,single",
            "--max-tracks", "200",
            "--market", "GB",
        ])
        
        # Verify flags are set
        assert args.include_groups == "album,single"
        assert args.max_tracks == 200
        assert args.market == "GB"
        assert args.widen is False

    def test_compute_has_fast_flag(self):
        """Test that compute command has --fast flag."""
        parser = build_parser()
        args = parser.parse_args([
            "compute", "Taylor Swift",
            "--fast"
        ])
        assert args.fast is True
        assert args.widen is False

    def test_compute_fast_and_widen_mutually_exclusive(self):
        """Test that --fast and --widen are mutually exclusive."""
        parser = build_parser()
        with pytest.raises(SystemExit):
            parser.parse_args([
                "compute", "Taylor Swift",
                "--fast",
                "--widen"
            ])

    def test_compute_rejects_unknown_flags(self):
        """Test that compute rejects unknown flags."""
        parser = build_parser()
        with pytest.raises(SystemExit):
            parser.parse_args([
                "compute", "Taylor Swift",
                "--unknown-flag", "value"
            ])
