"""Tests for API rate limiting and server-side caps."""
import pytest
from fastapi.testclient import TestClient

from drake_number.api import app, MAX_DEPTH_CAP, MAX_NODES_CAP, MAX_TRACKS_CAP


@pytest.fixture
def client():
    """Create a test client."""
    return TestClient(app)


class TestRateLimiting:
    """Tests for per-IP rate limiting."""
    
    def test_search_rate_limit(self, client):
        """Test that search endpoint enforces rate limits."""
        # Mock the search endpoint to avoid actual API calls
        with patch("drake_number.api.search_artist") as mock_search:
            mock_search.return_value = []
            
            # Make 31 requests quickly (limit is 30/minute)
            responses = []
            for i in range(31):
                response = client.get(f"/api/search?q=test{i}")
                responses.append(response)
            
            # The 31st request should be rate limited
            assert responses[-1].status_code == 429
            assert "rate limit" in responses[-1].text.lower() or "too many requests" in responses[-1].text.lower()
    
    def test_compute_rate_limit(self, client):
        """Test that compute endpoint enforces rate limits."""
        # Mock all dependencies
        with patch("drake_number.api.get_artist") as mock_get_artist:
            with patch("drake_number.api._resolve_target_artist") as mock_resolve:
                with patch("drake_number.api.cache.get_compute_result_cache") as mock_cache:
                    mock_get_artist.return_value = {"id": "test", "name": "Test Artist"}
                    mock_resolve.return_value = ("target_id", "Target Artist")
                    mock_cache.return_value = None  # Cache miss
                    
                    # Make 11 requests quickly (limit is 10/minute)
                    responses = []
                    for i in range(11):
                        response = client.post(
                            "/api/compute",
                            json={
                                "source": {"id": "test"},
                                "target": {"id": "target_id"},
                                "mode": "fast",
                            },
                        )
                        responses.append(response)
                    
                    # The 11th request should be rate limited
                    assert responses[-1].status_code == 429
    
    def test_artist_by_id_rate_limit(self, client):
        """Test that artist by ID endpoint enforces rate limits."""
        with patch("drake_number.api.get_artist") as mock_get_artist:
            mock_get_artist.return_value = {"id": "test", "name": "Test", "image_url": None}
            
            # Make 61 requests quickly (limit is 60/minute)
            responses = []
            for i in range(61):
                response = client.get(f"/api/artist/test{i}")
                responses.append(response)
            
            # The 61st request should be rate limited
            assert responses[-1].status_code == 429


class TestServerSideCaps:
    """Tests for server-side maximum caps."""
    
    def test_max_depth_cap_enforced(self, client):
        """Test that max_depth exceeding server cap returns error."""
        with patch("drake_number.api.get_artist") as mock_get_artist:
            mock_get_artist.return_value = {"id": "test", "name": "Test Artist"}
            
            response = client.post(
                "/api/compute",
                json={
                    "source": {"id": "source_id"},
                    "target": {"id": "target_id"},
                    "mode": "fast",
                    "max_depth": MAX_DEPTH_CAP + 1,  # Exceed cap
                    "max_nodes": 20000,
                },
            )
            
            assert response.status_code == 400
            data = response.json()
            assert data["code"] == "LIMIT_EXCEEDED"
            assert "max_depth" in data["message"].lower()
            assert str(MAX_DEPTH_CAP) in data["message"]
    
    def test_max_nodes_cap_enforced(self, client):
        """Test that max_nodes exceeding server cap returns error."""
        with patch("drake_number.api.get_artist") as mock_get_artist:
            mock_get_artist.return_value = {"id": "test", "name": "Test Artist"}
            
            response = client.post(
                "/api/compute",
                json={
                    "source": {"id": "source_id"},
                    "target": {"id": "target_id"},
                    "mode": "fast",
                    "max_depth": 6,
                    "max_nodes": MAX_NODES_CAP + 1,  # Exceed cap
                },
            )
            
            assert response.status_code == 400
            data = response.json()
            assert data["code"] == "LIMIT_EXCEEDED"
            assert "max_nodes" in data["message"].lower()
            assert str(MAX_NODES_CAP) in data["message"]
    
    def test_max_tracks_cap_enforced(self, client):
        """Test that max_tracks exceeding server cap returns error."""
        with patch("drake_number.api.get_artist") as mock_get_artist:
            mock_get_artist.return_value = {"id": "test", "name": "Test Artist"}
            
            response = client.post(
                "/api/compute",
                json={
                    "source": {"id": "source_id"},
                    "target": {"id": "target_id"},
                    "mode": "fast",
                    "max_depth": 6,
                    "max_nodes": 20000,
                    "max_tracks": MAX_TRACKS_CAP + 1,  # Exceed cap
                },
            )
            
            assert response.status_code == 400
            data = response.json()
            assert data["code"] == "LIMIT_EXCEEDED"
            assert "max_tracks" in data["message"].lower()
            assert str(MAX_TRACKS_CAP) in data["message"]
    
    def test_caps_applied_when_within_limit(self, client):
        """Test that caps are applied silently when client requests are within limits."""
        with patch("drake_number.api.get_artist") as mock_get_artist:
            with patch("drake_number.api._resolve_target_artist") as mock_resolve:
                with patch("drake_number.api.cache.get_compute_result_cache") as mock_cache:
                    with patch("drake_number.api.shortest_path") as mock_shortest_path:
                        with patch("drake_number.api.get_artist_neighbors") as mock_neighbors:
                            mock_get_artist.return_value = {"id": "test", "name": "Test Artist"}
                            mock_resolve.return_value = ("target_id", "Target Artist")
                            mock_cache.return_value = None  # Cache miss
                            mock_neighbors.return_value = {}  # No direct connection
                            mock_shortest_path.return_value = (None, {"nodes_visited": 0})
                            
                            # Request with values at the cap (should work, using capped values)
                            response = client.post(
                                "/api/compute",
                                json={
                                    "source": {"id": "source_id"},
                                    "target": {"id": "target_id"},
                                    "mode": "fast",
                                    "max_depth": MAX_DEPTH_CAP,
                                    "max_nodes": MAX_NODES_CAP,
                                    "max_tracks": MAX_TRACKS_CAP,
                                },
                            )
                            
                            # Should succeed (may return no path, but should not error)
                            assert response.status_code in [200, 404]  # 200 if path found, 404 if no path
                            
                            # Verify that capped values were used in the call
                            call_args = mock_shortest_path.call_args
                            assert call_args.kwargs["max_depth"] == MAX_DEPTH_CAP
                            assert call_args.kwargs["max_nodes"] == MAX_NODES_CAP
                            assert call_args.kwargs["max_tracks"] == MAX_TRACKS_CAP
    
    def test_caps_applied_when_client_exceeds_but_within_pydantic_limit(self, client):
        """Test that server caps override client input even if within Pydantic validation limit."""
        with patch("drake_number.api.get_artist") as mock_get_artist:
            mock_get_artist.return_value = {"id": "test", "name": "Test Artist"}
            
            # Request with values above server cap but within Pydantic max (le=20, le=200000, le=1000)
            # Pydantic will accept, but server should return error
            response = client.post(
                "/api/compute",
                json={
                    "source": {"id": "source_id"},
                    "target": {"id": "target_id"},
                    "mode": "fast",
                    "max_depth": MAX_DEPTH_CAP + 1,  # Exceeds cap
                    "max_nodes": 20000,  # Within cap
                    "max_tracks": 100,  # Within cap
                },
            )
            
            # Should return error for exceeded cap
            assert response.status_code == 400
            data = response.json()
            assert data["code"] == "LIMIT_EXCEEDED"


