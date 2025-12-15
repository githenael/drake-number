"""Unit tests for Spotify client HTTP request handling."""
import time
from unittest.mock import Mock, patch

import pytest

from drake_number.spotify_client import (
    SpotifyFetchFailed,
    _spotify_request,
    set_debug_http,
    set_request_delay,
)


class TestSpotifyRequestRetry:
    """Test retry logic for Spotify API requests."""

    def test_429_rate_limit_retry(self):
        """Test that 429 responses trigger retry with Retry-After header."""
        # Mock response with 429 and Retry-After header
        mock_response_429 = Mock()
        mock_response_429.status_code = 429
        mock_response_429.headers = {"Retry-After": "1"}
        mock_response_429.text = "Rate limited"

        # Mock successful response after retry
        mock_response_200 = Mock()
        mock_response_200.status_code = 200
        mock_response_200.json.return_value = {"data": "success"}

        with patch("drake_number.spotify_client.requests.get") as mock_get:
            # First call returns 429, second returns 200
            mock_get.side_effect = [mock_response_429, mock_response_200]

            # Reset global state
            set_request_delay(0.0)  # No throttle for test
            set_debug_http(False)

            with patch("time.sleep") as mock_sleep:
                response = _spotify_request("GET", "https://api.spotify.com/v1/test")

                # Should have slept once (for retry_after + jitter)
                assert mock_sleep.call_count == 1
                # Should have made 2 requests
                assert mock_get.call_count == 2
                # Should return successful response
                assert response.status_code == 200

    def test_429_exhausted_retries_raises(self):
        """Test that exhausted 429 retries raise SpotifyFetchFailed."""
        # Mock response with 429
        mock_response_429 = Mock()
        mock_response_429.status_code = 429
        mock_response_429.headers = {"Retry-After": "1"}
        mock_response_429.text = "Rate limited"

        with patch("drake_number.spotify_client.requests.get") as mock_get:
            # Always return 429 (exhaust retries)
            mock_get.return_value = mock_response_429

            set_request_delay(0.0)
            set_debug_http(False)

            with patch("time.sleep"):
                with pytest.raises(SpotifyFetchFailed) as exc_info:
                    _spotify_request("GET", "https://api.spotify.com/v1/test", max_retries=2)

                assert "Rate limited" in str(exc_info.value) or "429" in str(exc_info.value)
                # Should have tried max_retries + 1 times (initial + retries)
                assert mock_get.call_count == 3  # 1 initial + 2 retries

    def test_5xx_exponential_backoff(self):
        """Test that 5xx errors use exponential backoff."""
        # Mock 500 response
        mock_response_500 = Mock()
        mock_response_500.status_code = 500
        mock_response_500.text = "Internal server error"

        # Mock successful response after retries
        mock_response_200 = Mock()
        mock_response_200.status_code = 200

        with patch("drake_number.spotify_client.requests.get") as mock_get:
            # First two calls return 500, third returns 200
            mock_get.side_effect = [
                mock_response_500,
                mock_response_500,
                mock_response_200,
            ]

            set_request_delay(0.0)
            set_debug_http(False)

            with patch("time.sleep") as mock_sleep:
                response = _spotify_request("GET", "https://api.spotify.com/v1/test", max_retries=3)

                # Should have slept twice (exponential backoff: 2^0, 2^1)
                assert mock_sleep.call_count == 2
                # Should have made 3 requests
                assert mock_get.call_count == 3
                assert response.status_code == 200

    def test_timeout_retry(self):
        """Test that timeouts trigger retry with exponential backoff."""
        from requests import Timeout

        with patch("drake_number.spotify_client.requests.get") as mock_get:
            # First call times out, second succeeds
            mock_get.side_effect = [
                Timeout("Request timeout"),
                Mock(status_code=200),
            ]

            set_request_delay(0.0)
            set_debug_http(False)

            with patch("time.sleep") as mock_sleep:
                response = _spotify_request("GET", "https://api.spotify.com/v1/test")

                # Should have slept once
                assert mock_sleep.call_count == 1
                # Should have made 2 requests
                assert mock_get.call_count == 2
                assert response.status_code == 200

    def test_exhausted_retries_raises(self):
        """Test that exhausted retries raise SpotifyFetchFailed."""
        from requests import Timeout

        with patch("drake_number.spotify_client.requests.get") as mock_get:
            # Always timeout
            mock_get.side_effect = Timeout("Request timeout")

            set_request_delay(0.0)
            set_debug_http(False)

            with patch("time.sleep"):
                with pytest.raises(SpotifyFetchFailed) as exc_info:
                    _spotify_request("GET", "https://api.spotify.com/v1/test", max_retries=2)

                assert "timeout" in str(exc_info.value).lower() or "network" in str(
                    exc_info.value
                ).lower()
                # Should have tried max_retries + 1 times
                assert mock_get.call_count == 3

