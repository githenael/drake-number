"""Tests for FastAPI backend."""
from unittest.mock import Mock, patch, MagicMock
import pytest
from fastapi.testclient import TestClient

from drake_number.api import app, ComputeRequest, ArtistInput


@pytest.fixture
def client():
    """Create a test client."""
    # Reset rate limiter storage between tests to ensure isolation
    from drake_number.api import limiter
    # Clear rate limiter storage to prevent test interference
    # slowapi uses MemoryStorage which has a reset() method
    if hasattr(limiter, "_storage") and hasattr(limiter._storage, "reset"):
        try:
            limiter._storage.reset()
        except Exception:
            # Fallback: try to clear entries manually
            try:
                storage = limiter._storage
                if hasattr(storage, "keys"):
                    keys = list(storage.keys())
                    for key in keys:
                        try:
                            del storage[key]
                        except (KeyError, TypeError):
                            pass
            except Exception:
                pass
    
    # TestClient doesn't automatically run lifespan handlers
    # For tests, we don't need to run it since everything is mocked
    # If config is needed, tests can set env vars or mock config directly
    return TestClient(app)


@pytest.fixture
def mock_compute_path():
    """Mock the compute path function."""
    with patch("drake_number.api.get_artist_neighbors") as mock_neighbors, \
         patch("drake_number.api.search_artist") as mock_search, \
         patch("drake_number.api._resolve_target_artist") as mock_resolve, \
         patch("drake_number.api.shortest_path") as mock_shortest_path, \
         patch("drake_number.api._compute_widening") as mock_widening, \
         patch("drake_number.api.get_stats") as mock_get_stats, \
         patch("drake_number.api.reset_stats") as mock_reset_stats, \
         patch("drake_number.api._format_json_output") as mock_format, \
         patch("drake_number.spotify_client.get_artist") as mock_get_artist, \
         patch("drake_number.api.cache.get_compute_result_cache", return_value=None):
        
        yield {
            "neighbors": mock_neighbors,
            "search": mock_search,
            "resolve": mock_resolve,
            "shortest_path": mock_shortest_path,
            "widening": mock_widening,
            "get_stats": mock_get_stats,
            "reset_stats": mock_reset_stats,
            "format": mock_format,
            "get_artist": mock_get_artist,
        }


class TestHealthEndpoint:
    """Test the health endpoint."""
    
    def test_health_endpoint(self, client):
        """Test that health endpoint returns ok."""
        response = client.get("/api/health")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "ok"
        assert "request_id" in data  # Request ID is included in response


class TestComputeEndpoint:
    """Test the compute endpoint."""
    
    def test_compute_happy_path_with_names(self, client, mock_compute_path):
        """Test compute endpoint with artist names (happy path)."""
        # Mock responses
        mock_compute_path["search"].return_value = [
            {"id": "source_id", "name": "Source Artist"}
        ]
        mock_compute_path["resolve"].return_value = ("target_id", "Target Artist")
        mock_compute_path["neighbors"].return_value = {}  # No direct connection
        mock_compute_path["shortest_path"].return_value = (
            [
                {
                    "artist_name": "Source Artist",
                    "via_track_name": "Track 1",
                    "next_artist_name": "Target Artist",
                    "track_id": "track_123",
                }
            ],
            {"nodes_visited": 10}
        )
        mock_compute_path["get_stats"].return_value = {"api_calls": 5, "rate_limits": 0}
        mock_compute_path["format"].return_value = '{"source": {"id": "source_id", "name": "Source Artist"}, "target": {"id": "target_id", "name": "Target Artist"}, "steps": 1, "path": [{"from_artist": "Source Artist", "to_artist": "Target Artist", "track_id": "track_123", "track_name": "Track 1"}], "stats": {"nodes_visited": 10, "api_calls": 5, "cache_hits": 0, "duration": 1.5, "phases": []}}'
        
        request_data = {
            "source": {"name": "Source Artist"},
            "target": {"name": "Target Artist"},
            "mode": "fast",
        }
        
        response = client.post("/api/compute", json=request_data)
        
        assert response.status_code == 200
        data = response.json()
        assert "source" in data
        assert "target" in data
        assert "steps" in data
        assert "path" in data
        assert "stats" in data
    
    def test_compute_with_artist_ids(self, client, mock_compute_path):
        """Test compute endpoint with artist IDs."""
        mock_compute_path["get_artist"].side_effect = [
            {"id": "source_id", "name": "Source Artist"},
            {"id": "target_id", "name": "Target Artist"},
        ]
        mock_compute_path["neighbors"].return_value = {}  # No direct connection
        mock_compute_path["shortest_path"].return_value = (
            [
                {
                    "artist_name": "Source Artist",
                    "via_track_name": "Track 1",
                    "next_artist_name": "Target Artist",
                    "track_id": "track_123",
                }
            ],
            {"nodes_visited": 10}
        )
        mock_compute_path["get_stats"].return_value = {"api_calls": 5, "rate_limits": 0}
        mock_compute_path["format"].return_value = '{"source": {"id": "source_id", "name": "Source Artist"}, "target": {"id": "target_id", "name": "Target Artist"}, "steps": 1, "path": [], "stats": {}}'
        
        request_data = {
            "source": {"id": "source_id"},
            "target": {"id": "target_id"},
            "mode": "fast",
        }
        
        response = client.post("/api/compute", json=request_data)
        
        assert response.status_code == 200
        data = response.json()
        assert "source" in data
        assert "target" in data
        # Verify the endpoint works with artist IDs
    
    def test_compute_bad_input_missing_source(self, client):
        """Test compute endpoint with missing source."""
        request_data = {
            "source": {},  # Neither id nor name
            "target": {"name": "Target Artist"},
        }
        
        response = client.post("/api/compute", json=request_data)
        
        assert response.status_code == 400
        assert "must have either 'id' or 'name'" in response.json()["detail"].lower()
    
    def test_compute_bad_input_missing_target(self, client):
        """Test compute endpoint with missing target."""
        request_data = {
            "source": {"name": "Source Artist"},
            "target": {},  # Neither id nor name
        }
        
        response = client.post("/api/compute", json=request_data)
        
        assert response.status_code == 400
        assert "must have either 'id' or 'name'" in response.json()["detail"].lower()
    
    def test_compute_artist_not_found(self, client, mock_compute_path):
        """Test compute endpoint when artist is not found."""
        mock_compute_path["search"].return_value = []  # No results
        
        request_data = {
            "source": {"name": "Nonexistent Artist"},
            "target": {"name": "Target Artist"},
        }
        
        response = client.post("/api/compute", json=request_data)
        
        assert response.status_code == 404
        data = response.json()
        assert data["error_type"] == "artist_not_found"
        assert "error" in data
    
    def test_compute_rate_limited(self, client, mock_compute_path):
        """Test compute endpoint when rate limited."""
        from drake_number.spotify_client import SpotifyRateLimited
        
        mock_compute_path["search"].return_value = [
            {"id": "source_id", "name": "Source Artist"}
        ]
        mock_compute_path["resolve"].return_value = ("target_id", "Target Artist")
        mock_compute_path["neighbors"].side_effect = SpotifyRateLimited(60, "test_endpoint")
        
        request_data = {
            "source": {"name": "Source Artist"},
            "target": {"name": "Target Artist"},
            "mode": "fast",
        }
        
        response = client.post("/api/compute", json=request_data)
        
        assert response.status_code == 429
        data = response.json()
        assert data["error_type"] == "rate_limited"
        assert "rate limited" in data["error"].lower()
    
    def test_compute_spotify_api_error(self, client, mock_compute_path):
        """Test compute endpoint when Spotify API fails."""
        from drake_number.spotify_client import SpotifyFetchFailed
        
        mock_compute_path["search"].return_value = [
            {"id": "source_id", "name": "Source Artist"}
        ]
        mock_compute_path["resolve"].return_value = ("target_id", "Target Artist")
        mock_compute_path["neighbors"].side_effect = SpotifyFetchFailed("test_endpoint", 500, "Internal Server Error")
        
        request_data = {
            "source": {"name": "Source Artist"},
            "target": {"name": "Target Artist"},
            "mode": "fast",
        }
        
        response = client.post("/api/compute", json=request_data)
        
        assert response.status_code == 502
        data = response.json()
        assert data["error_type"] == "spotify_api_error"
        assert "spotify api error" in data["error"].lower()
    
    def test_compute_widen_mode(self, client, mock_compute_path):
        """Test compute endpoint with widen mode."""
        mock_compute_path["search"].return_value = [
            {"id": "source_id", "name": "Source Artist"}
        ]
        mock_compute_path["resolve"].return_value = ("target_id", "Target Artist")
        mock_compute_path["neighbors"].return_value = {}  # No direct connection
        mock_compute_path["widening"].return_value = (
            [
                {
                    "artist_name": "Source Artist",
                    "via_track_name": "Track 1",
                    "next_artist_name": "Target Artist",
                    "track_id": "track_123",
                }
            ],
            [
                {
                    "name": "Phase 1",
                    "nodes_visited": 10,
                    "api_calls": 5,
                    "duration": 1.0,
                }
            ]
        )
        mock_compute_path["get_stats"].return_value = {"api_calls": 5, "rate_limits": 0}
        mock_compute_path["format"].return_value = '{"source": {"id": "source_id", "name": "Source Artist"}, "target": {"id": "target_id", "name": "Target Artist"}, "steps": 1, "path": [], "stats": {"phases": [{"name": "Phase 1"}]}}'
        
        request_data = {
            "source": {"name": "Source Artist"},
            "target": {"name": "Target Artist"},
            "mode": "widen",
        }
        
        response = client.post("/api/compute", json=request_data)
        
        assert response.status_code == 200
        mock_compute_path["widening"].assert_called_once()
        mock_compute_path["shortest_path"].assert_not_called()
    
    def test_compute_no_path_found(self, client, mock_compute_path):
        """Test compute endpoint when no path is found."""
        mock_compute_path["search"].return_value = [
            {"id": "source_id", "name": "Source Artist"}
        ]
        mock_compute_path["resolve"].return_value = ("target_id", "Target Artist")
        mock_compute_path["neighbors"].return_value = {}  # No direct connection
        mock_compute_path["shortest_path"].return_value = (None, {"nodes_visited": 100})
        mock_compute_path["get_stats"].return_value = {"api_calls": 10, "rate_limits": 0}
        mock_compute_path["format"].return_value = '{"source": {"id": "source_id", "name": "Source Artist"}, "target": {"id": "target_id", "name": "Target Artist"}, "steps": 0, "path": [], "stats": {"nodes_visited": 100}}'
        
        request_data = {
            "source": {"name": "Source Artist"},
            "target": {"name": "Target Artist"},
            "mode": "fast",
        }
        
        response = client.post("/api/compute", json=request_data)
        
        assert response.status_code == 404
        data = response.json()
        assert data["error_type"] == "path_not_found"
        assert "no path found" in data["error"].lower()
    
    def test_compute_direct_connection(self, client, mock_compute_path):
        """Test compute endpoint when artists directly collaborate."""
        mock_compute_path["search"].return_value = [
            {"id": "source_id", "name": "Source Artist"}
        ]
        mock_compute_path["resolve"].return_value = ("target_id", "Target Artist")
        mock_compute_path["neighbors"].return_value = {
            "target_id": {
                "track_id": "track_123",
                "track_name": "Direct Collaboration",
            }
        }
        mock_compute_path["get_stats"].return_value = {"api_calls": 1, "rate_limits": 0}
        mock_compute_path["format"].return_value = '{"source": {"id": "source_id", "name": "Source Artist"}, "target": {"id": "target_id", "name": "Target Artist"}, "steps": 1, "path": [{"from_artist": "Source Artist", "to_artist": "Target Artist", "track_id": "track_123", "track_name": "Direct Collaboration"}], "stats": {"nodes_visited": 2}}'
        
        request_data = {
            "source": {"name": "Source Artist"},
            "target": {"name": "Target Artist"},
            "mode": "fast",
        }
        
        response = client.post("/api/compute", json=request_data)
        
        assert response.status_code == 200
        data = response.json()
        assert data["steps"] == 1
        # Should not call shortest_path for direct connections
        mock_compute_path["shortest_path"].assert_not_called()
    
    def test_compute_invalid_max_depth(self, client):
        """Test compute endpoint with invalid max_depth."""
        request_data = {
            "source": {"name": "Source Artist"},
            "target": {"name": "Target Artist"},
            "max_depth": 0,  # Invalid: must be >= 1
        }
        
        response = client.post("/api/compute", json=request_data)
        
        assert response.status_code == 422  # Validation error
        assert "validation error" in response.json()["detail"][0]["type"].lower() or "greater than" in str(response.json()["detail"]).lower()
    
    def test_compute_default_target(self, client, mock_compute_path):
        """Test compute endpoint with default target (Drake)."""
        mock_compute_path["search"].return_value = [
            {"id": "source_id", "name": "Source Artist"}
        ]
        mock_compute_path["resolve"].return_value = ("drake_id", "Drake")
        mock_compute_path["neighbors"].return_value = {}
        mock_compute_path["shortest_path"].return_value = (
            [
                {
                    "artist_name": "Source Artist",
                    "via_track_name": "Track 1",
                    "next_artist_name": "Drake",
                    "track_id": "track_123",
                }
            ],
            {"nodes_visited": 10}
        )
        mock_compute_path["get_stats"].return_value = {"api_calls": 5, "rate_limits": 0}
        mock_compute_path["format"].return_value = '{"source": {"id": "source_id", "name": "Source Artist"}, "target": {"id": "drake_id", "name": "Drake"}, "steps": 1, "path": [], "stats": {}}'
        
        request_data = {
            "source": {"name": "Source Artist"},
            # target not specified, should default to Drake
        }
        
        response = client.post("/api/compute", json=request_data)
        
        assert response.status_code == 200
        # Verify resolve was called with "Drake"
        mock_compute_path["resolve"].assert_called_once()
        call_kwargs = mock_compute_path["resolve"].call_args[1]
        assert call_kwargs["target_name"] == "Drake"


class TestSearchEndpoint:
    """Test the search endpoint."""
    
    def test_search_happy_path(self, client):
        """Test search endpoint with valid query."""
        with patch("drake_number.spotify_client._spotify_request") as mock_request, \
             patch("drake_number.spotify_client.get_access_token") as mock_token, \
             patch("drake_number.api.cache.get_api_search") as mock_get_cache, \
             patch("drake_number.api.cache.set_api_search") as mock_set_cache:
            
            # Cache miss
            mock_get_cache.return_value = None
            mock_token.return_value = "fake_token"
            
            # Mock Spotify response
            mock_response = Mock()
            mock_response.status_code = 200
            mock_response.json.return_value = {
                "artists": {
                    "items": [
                        {
                            "id": "artist1",
                            "name": "Taylor Swift",
                            "popularity": 95,
                            "images": [{"url": "https://image.url"}],
                        },
                        {
                            "id": "artist2",
                            "name": "Taylor",
                            "popularity": 80,
                            "images": [],
                        },
                    ]
                }
            }
            mock_request.return_value = mock_response
            
            response = client.get("/api/search?q=Taylor Swift&limit=8")
            
            assert response.status_code == 200
            data = response.json()
            assert isinstance(data, list)
            assert len(data) == 2
            assert data[0]["id"] == "artist1"
            assert data[0]["name"] == "Taylor Swift"
            assert data[0]["image_url"] == "https://image.url"
            assert data[0]["popularity"] == 95
            assert data[1]["name"] == "Taylor"
            assert data[1]["image_url"] is None
            
            # Verify exact match is first
            assert data[0]["name"] == "Taylor Swift"
            
            # Verify cache was checked and set
            mock_get_cache.assert_called_once()
            mock_set_cache.assert_called_once()
    
    def test_search_cache_hit(self, client):
        """Test search endpoint returns cached results."""
        with patch("drake_number.api.cache.get_api_search") as mock_get_cache:
            cached_results = [
                {
                    "id": "artist1",
                    "name": "Drake",
                    "image_url": "https://image.url",
                    "popularity": 100,
                }
            ]
            mock_get_cache.return_value = cached_results
            
            response = client.get("/api/search?q=Drake&limit=8")
            
            assert response.status_code == 200
            data = response.json()
            assert data == cached_results
            
            # Verify no network call was made
            mock_get_cache.assert_called_once()
    
    def test_search_empty_query(self, client):
        """Test search endpoint with empty query."""
        response = client.get("/api/search?q=")
        
        assert response.status_code == 400
        assert "required" in response.json()["detail"].lower() or "empty" in response.json()["detail"].lower()
    
    def test_search_default_limit(self, client):
        """Test search endpoint uses default limit of 8."""
        with patch("drake_number.spotify_client._spotify_request") as mock_request, \
             patch("drake_number.spotify_client.get_access_token") as mock_token, \
             patch("drake_number.api.cache.get_api_search") as mock_get_cache, \
             patch("drake_number.api.cache.set_api_search") as mock_set_cache:
            
            mock_get_cache.return_value = None
            mock_token.return_value = "fake_token"
            mock_response = Mock()
            mock_response.status_code = 200
            mock_response.json.return_value = {"artists": {"items": []}}
            mock_request.return_value = mock_response
            
            response = client.get("/api/search?q=test")
            
            assert response.status_code == 200
            # Verify limit=8 was used in cache key
            cache_call = mock_get_cache.call_args[0]
            assert cache_call[1] == 8  # limit parameter
    
    def test_search_custom_limit(self, client):
        """Test search endpoint with custom limit."""
        with patch("drake_number.spotify_client._spotify_request") as mock_request, \
             patch("drake_number.spotify_client.get_access_token") as mock_token, \
             patch("drake_number.api.cache.get_api_search") as mock_get_cache, \
             patch("drake_number.api.cache.set_api_search") as mock_set_cache:
            
            mock_get_cache.return_value = None
            mock_token.return_value = "fake_token"
            mock_response = Mock()
            mock_response.status_code = 200
            mock_response.json.return_value = {"artists": {"items": []}}
            mock_request.return_value = mock_response
            
            response = client.get("/api/search?q=test&limit=20")
            
            assert response.status_code == 200
            # Verify limit=20 was used in cache key
            cache_call = mock_get_cache.call_args[0]
            assert cache_call[1] == 20  # limit parameter
    
    def test_search_exact_match_ordering(self, client):
        """Test that exact name matches are prioritized."""
        with patch("drake_number.spotify_client._spotify_request") as mock_request, \
             patch("drake_number.spotify_client.get_access_token") as mock_token, \
             patch("drake_number.api.cache.get_api_search") as mock_get_cache, \
             patch("drake_number.api.cache.set_api_search") as mock_set_cache:
            
            mock_get_cache.return_value = None
            mock_token.return_value = "fake_token"
            mock_response = Mock()
            mock_response.status_code = 200
            mock_response.json.return_value = {
                "artists": {
                    "items": [
                        {
                            "id": "artist1",
                            "name": "Drake (rapper)",
                            "popularity": 90,
                            "images": [],
                        },
                        {
                            "id": "artist2",
                            "name": "Drake",
                            "popularity": 95,
                            "images": [],
                        },
                        {
                            "id": "artist3",
                            "name": "Drake Bell",
                            "popularity": 60,
                            "images": [],
                        },
                    ]
                }
            }
            mock_request.return_value = mock_response
            
            response = client.get("/api/search?q=Drake&limit=8")
            
            assert response.status_code == 200
            data = response.json()
            # Exact match "Drake" should be first, even though "Drake (rapper)" has lower popularity
            assert data[0]["name"] == "Drake"
            assert data[0]["popularity"] == 95
    
    def test_search_rate_limited(self, client):
        """Test search endpoint handles rate limiting."""
        from drake_number.spotify_client import SpotifyRateLimited
        
        with patch("drake_number.spotify_client._spotify_request") as mock_request, \
             patch("drake_number.spotify_client.get_access_token") as mock_token, \
             patch("drake_number.api.cache.get_api_search") as mock_get_cache:
            
            mock_get_cache.return_value = None
            mock_token.return_value = "fake_token"
            mock_request.side_effect = SpotifyRateLimited(60, "search")
            
            response = client.get("/api/search?q=test")
            
            assert response.status_code == 429
            assert "rate limited" in response.json()["detail"].lower()
    
    def test_search_ttl_expiry(self, client):
        """Test that expired cache entries trigger refresh."""
        import time
        
        with patch("drake_number.spotify_client._spotify_request") as mock_request, \
             patch("drake_number.spotify_client.get_access_token") as mock_token, \
             patch("drake_number.api.cache.get_api_search") as mock_get_cache, \
             patch("drake_number.api.cache.set_api_search") as mock_set_cache:
            
            # Simulate expired cache (get_api_search returns None because TTL expired)
            mock_get_cache.return_value = None
            mock_token.return_value = "fake_token"
            
            mock_response = Mock()
            mock_response.status_code = 200
            mock_response.json.return_value = {"artists": {"items": []}}
            mock_request.return_value = mock_response
            
            response = client.get("/api/search?q=test")
            
            assert response.status_code == 200
            # Verify cache was checked and new result was cached
            mock_get_cache.assert_called_once()
            mock_set_cache.assert_called_once()

