"""E2E tests for API endpoints using mock provider."""
import os
import pytest
from fastapi.testclient import TestClient

# Set PROVIDER=mock before importing api (before config is initialized)
os.environ["PROVIDER"] = "mock"
os.environ["SPOTIFY_CLIENT_ID"] = "mock_client_id"
os.environ["SPOTIFY_CLIENT_SECRET"] = "mock_client_secret"

from drake_number.api import app


@pytest.fixture
def client():
    """Create test client with mock provider."""
    # Reset provider initialization by clearing the module-level state
    # This ensures fresh initialization for each test
    from drake_number import provider
    provider._search_artist_fn = None
    provider._get_artist_fn = None
    provider._get_artist_neighbors_fn = None
    provider._get_tracks_batch_fn = None
    
    # Re-initialize config and provider
    from drake_number.config import init_config
    from drake_number.provider import init_provider
    config = init_config()
    init_provider(config)
    
    return TestClient(app)


def test_search_endpoint_with_mock_provider(client):
    """Test /api/search endpoint returns deterministic results from mock provider."""
    # Search for "Drake"
    response = client.get("/api/search?q=Drake&limit=5")
    if response.status_code != 200:
        print(f"Error response: {response.status_code}")
        print(f"Response body: {response.text}")
    assert response.status_code == 200
    
    data = response.json()
    assert isinstance(data, list)
    assert len(data) > 0
    
    # Check first result is Drake
    drake = data[0]
    assert drake["id"] == "artist-drake"
    assert drake["name"] == "Drake"
    assert drake["popularity"] == 95
    assert drake["image_url"] == "https://example.com/drake.jpg"
    
    # Search for "Taylor"
    response = client.get("/api/search?q=Taylor&limit=5")
    assert response.status_code == 200
    
    data = response.json()
    assert isinstance(data, list)
    assert len(data) > 0
    
    # Check first result is Taylor Swift
    taylor = data[0]
    assert taylor["id"] == "artist-taylor"
    assert taylor["name"] == "Taylor Swift"
    assert taylor["popularity"] == 98
    assert taylor["image_url"] == "https://example.com/taylor.jpg"
    
    # Search for non-existent artist
    response = client.get("/api/search?q=NonexistentArtist&limit=5")
    assert response.status_code == 200
    
    data = response.json()
    # Should return empty list or no matches
    assert isinstance(data, list)


def test_compute_endpoint_with_mock_provider(client):
    """Test /api/compute endpoint returns deterministic path from mock provider."""
    # Compute path from Taylor Swift to Drake
    # Expected path: Taylor -> Kendrick -> Drake (via "Bad Blood (Remix)" and "Poetic Justice")
    response = client.post(
        "/api/compute",
        json={
            "source": {"id": "artist-taylor"},
            "target": {"id": "artist-drake"},
            "mode": "fast",
        }
    )
    
    if response.status_code != 200:
        print(f"Error response: {response.status_code}")
        print(f"Response body: {response.text}")
    assert response.status_code == 200
    
    data = response.json()
    assert data["source"]["id"] == "artist-taylor"
    assert data["source"]["name"] == "Taylor Swift"
    assert data["target"]["id"] == "artist-drake"
    assert data["target"]["name"] == "Drake"
    
    # Should find a path
    assert data["steps"] >= 1
    assert "path" in data
    assert isinstance(data["path"], list)
    assert len(data["path"]) > 0
    
    # Check path structure
    for step in data["path"]:
        assert "from_artist" in step or "artist_name" in step
        assert "to_artist" in step or "next_artist_name" in step
        assert "track_id" in step or "via_track_name" in step
    
    # Verify path includes expected artists (Taylor -> Kendrick -> Drake)
    path_str = str(data["path"]).lower()
    assert "taylor" in path_str or "swift" in path_str
    assert "kendrick" in path_str or "lamar" in path_str
    assert "drake" in path_str


def test_compute_direct_connection_with_mock_provider(client):
    """Test /api/compute with direct connection (Drake <-> Kendrick)."""
    response = client.post(
        "/api/compute",
        json={
            "source": {"id": "artist-drake"},
            "target": {"id": "artist-kendrick"},
            "mode": "fast",
        }
    )
    
    assert response.status_code == 200
    
    data = response.json()
    assert data["steps"] == 1  # Direct connection
    assert len(data["path"]) == 1
    
    # Check the track is "Poetic Justice"
    step = data["path"][0]
    track_name = step.get("track_name") or step.get("via_track_name", "")
    assert "poetic justice" in track_name.lower()


def test_compute_with_search_by_name(client):
    """Test /api/compute using artist names instead of IDs."""
    response = client.post(
        "/api/compute",
        json={
            "source": {"name": "Taylor Swift"},
            "target": {"name": "Drake"},
            "mode": "fast",
        }
    )
    
    if response.status_code != 200:
        print(f"Error response: {response.status_code}")
        print(f"Response body: {response.text}")
    assert response.status_code == 200
    
    data = response.json()
    assert data["source"]["name"] == "Taylor Swift"
    assert data["target"]["name"] == "Drake"
    assert data["steps"] >= 1


def test_search_results_are_stable(client):
    """Test that search results are deterministic (same query returns same results)."""
    # First search
    response1 = client.get("/api/search?q=Drake&limit=5")
    assert response1.status_code == 200
    data1 = response1.json()
    
    # Second search (should be identical)
    response2 = client.get("/api/search?q=Drake&limit=5")
    assert response2.status_code == 200
    data2 = response2.json()
    
    # Results should be identical
    assert data1 == data2
    
    # Check specific fields match
    assert len(data1) == len(data2)
    if len(data1) > 0:
        assert data1[0]["id"] == data2[0]["id"]
        assert data1[0]["name"] == data2[0]["name"]
        assert data1[0]["popularity"] == data2[0]["popularity"]


def test_compute_results_are_stable(client):
    """Test that compute results are deterministic (same inputs return same path)."""
    # First compute
    response1 = client.post(
        "/api/compute",
        json={
            "source": {"id": "artist-taylor"},
            "target": {"id": "artist-drake"},
            "mode": "fast",
        }
    )
    assert response1.status_code == 200
    data1 = response1.json()
    
    # Second compute (should be identical)
    response2 = client.post(
        "/api/compute",
        json={
            "source": {"id": "artist-taylor"},
            "target": {"id": "artist-drake"},
            "mode": "fast",
        }
    )
    assert response2.status_code == 200
    data2 = response2.json()
    
    # Results should be identical (same path, same steps)
    assert data1["steps"] == data2["steps"]
    assert len(data1["path"]) == len(data2["path"])
    
    # Path structure should match
    for i, (step1, step2) in enumerate(zip(data1["path"], data2["path"])):
        # Compare track IDs if available
        track1 = step1.get("track_id") or step1.get("via_track_name", "")
        track2 = step2.get("track_id") or step2.get("via_track_name", "")
        assert track1 == track2, f"Step {i} track mismatch: {track1} != {track2}"


def test_mock_provider_results_include_artist_images(client):
    """Images must come from the mock provider, not a real Spotify call."""
    response = client.post(
        "/api/compute",
        json={
            "source": {"id": "artist-taylor"},
            "target": {"id": "artist-drake"},
            "mode": "fast",
        },
    )
    assert response.status_code == 200
    data = response.json()
    assert data["source"]["image_url"] == "https://example.com/taylor.jpg"
    assert data["target"]["image_url"] == "https://example.com/drake.jpg"
