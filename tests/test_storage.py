"""Unit tests for storage abstraction layer."""
import pytest
import time
from typing import Dict, Any, List

from drake_number.storage import (
    ResultStore,
    NeighborStore,
    ArtistSearchStore,
    ALGO_VERSION,
    DEFAULT_TTL_SECONDS,
)
from drake_number.storage_memory import (
    MemoryResultStore,
    MemoryNeighborStore,
    MemoryArtistSearchStore,
)


class TestMemoryResultStore:
    """Tests for MemoryResultStore."""
    
    def test_get_compute_result_missing(self):
        """Test getting a result that doesn't exist returns None."""
        store = MemoryResultStore()
        result = store.get_compute_result(
            source_id="artist1",
            target_id="artist2",
            mode="fast",
            max_depth=5,
            max_nodes=1000,
            max_tracks=50,
            include_groups="album,single",
            market="US",
            refine=False,
        )
        assert result is None
    
    def test_set_and_get_compute_result(self):
        """Test setting and getting a compute result."""
        store = MemoryResultStore()
        result_data = {
            "source": {"id": "artist1", "name": "Artist 1"},
            "target": {"id": "artist2", "name": "Artist 2"},
            "steps": 2,
            "path": [
                {
                    "from_artist": "Artist 1",
                    "to_artist": "Artist 2",
                    "track_name": "Track",
                    "track_id": "track1",
                }
            ],
        }
        
        store.set_compute_result(
            source_id="artist1",
            target_id="artist2",
            mode="fast",
            max_depth=5,
            max_nodes=1000,
            max_tracks=50,
            include_groups="album,single",
            market="US",
            refine=False,
            result=result_data,
        )
        
        cached = store.get_compute_result(
            source_id="artist1",
            target_id="artist2",
            mode="fast",
            max_depth=5,
            max_nodes=1000,
            max_tracks=50,
            include_groups="album,single",
            market="US",
            refine=False,
        )
        
        assert cached is not None
        assert cached["steps"] == 2
        assert len(cached["path"]) == 1
    
    def test_compute_result_ttl_expiry(self):
        """Test that expired results are not returned."""
        store = MemoryResultStore()
        result_data = {"steps": 1, "path": []}
        
        store.set_compute_result(
            source_id="artist1",
            target_id="artist2",
            mode="fast",
            max_depth=5,
            max_nodes=1000,
            max_tracks=50,
            include_groups="album,single",
            market="US",
            refine=False,
            result=result_data,
        )
        
        # Manually expire by waiting (or mock time)
        # For now, we'll test with a very short TTL
        time.sleep(0.01)  # Small delay
        
        cached = store.get_compute_result(
            source_id="artist1",
            target_id="artist2",
            mode="fast",
            max_depth=5,
            max_nodes=1000,
            max_tracks=50,
            include_groups="album,single",
            market="US",
            refine=False,
            ttl_seconds=0.001,  # Very short TTL
        )
        
        assert cached is None
    
    def test_compute_result_different_settings(self):
        """Test that different settings produce different cache keys."""
        store = MemoryResultStore()
        result1 = {"steps": 1, "path": []}
        result2 = {"steps": 2, "path": []}
        
        store.set_compute_result(
            source_id="artist1",
            target_id="artist2",
            mode="fast",
            max_depth=5,
            max_nodes=1000,
            max_tracks=50,
            include_groups="album,single",
            market="US",
            refine=False,
            result=result1,
        )
        
        store.set_compute_result(
            source_id="artist1",
            target_id="artist2",
            mode="widen",
            max_depth=5,
            max_nodes=1000,
            max_tracks=None,
            include_groups=None,
            market="US",
            refine=False,
            result=result2,
        )
        
        # Different modes should return different results
        cached_fast = store.get_compute_result(
            source_id="artist1",
            target_id="artist2",
            mode="fast",
            max_depth=5,
            max_nodes=1000,
            max_tracks=50,
            include_groups="album,single",
            market="US",
            refine=False,
        )
        
        cached_widen = store.get_compute_result(
            source_id="artist1",
            target_id="artist2",
            mode="widen",
            max_depth=5,
            max_nodes=1000,
            max_tracks=None,
            include_groups=None,
            market="US",
            refine=False,
        )
        
        assert cached_fast["steps"] == 1
        assert cached_widen["steps"] == 2


class TestMemoryNeighborStore:
    """Tests for MemoryNeighborStore."""
    
    def test_get_artist_neighbors_missing(self):
        """Test getting neighbors that don't exist returns None."""
        store = MemoryNeighborStore()
        neighbors = store.get_artist_neighbors(
            artist_id="artist1",
            include_groups="album,single",
            max_tracks=50,
            market="US",
        )
        assert neighbors is None
    
    def test_set_and_get_artist_neighbors(self):
        """Test setting and getting artist neighbors."""
        store = MemoryNeighborStore()
        neighbors_data = {
            "neighbor1": {
                "track_id": "track1",
                "track_name": "Track 1",
                "cover_url": "https://example.com/cover1.jpg",
                "neighbor_name": "Neighbor 1",
                "neighbor_image": "https://example.com/neighbor1.jpg",
            }
        }
        
        store.set_artist_neighbors(
            artist_id="artist1",
            include_groups="album,single",
            max_tracks=50,
            market="US",
            neighbors=neighbors_data,
        )
        
        cached = store.get_artist_neighbors(
            artist_id="artist1",
            include_groups="album,single",
            max_tracks=50,
            market="US",
        )
        
        assert cached is not None
        assert "neighbor1" in cached
        assert cached["neighbor1"]["track_name"] == "Track 1"
    
    def test_artist_neighbors_ttl_expiry(self):
        """Test that expired neighbors are not returned."""
        store = MemoryNeighborStore()
        neighbors_data = {"neighbor1": {"track_id": "track1", "track_name": "Track 1"}}
        
        store.set_artist_neighbors(
            artist_id="artist1",
            include_groups="album,single",
            max_tracks=50,
            market="US",
            neighbors=neighbors_data,
        )
        
        time.sleep(0.01)
        
        cached = store.get_artist_neighbors(
            artist_id="artist1",
            include_groups="album,single",
            max_tracks=50,
            market="US",
            ttl_seconds=0.001,
        )
        
        assert cached is None
    
    def test_artist_neighbors_different_settings(self):
        """Test that different settings produce different cache keys."""
        store = MemoryNeighborStore()
        neighbors1 = {"neighbor1": {"track_id": "track1"}}
        neighbors2 = {"neighbor2": {"track_id": "track2"}}
        
        store.set_artist_neighbors(
            artist_id="artist1",
            include_groups="album,single",
            max_tracks=50,
            market="US",
            neighbors=neighbors1,
        )
        
        store.set_artist_neighbors(
            artist_id="artist1",
            include_groups="album",
            max_tracks=100,
            market="GB",
            neighbors=neighbors2,
        )
        
        cached1 = store.get_artist_neighbors(
            artist_id="artist1",
            include_groups="album,single",
            max_tracks=50,
            market="US",
        )
        
        cached2 = store.get_artist_neighbors(
            artist_id="artist1",
            include_groups="album",
            max_tracks=100,
            market="GB",
        )
        
        assert "neighbor1" in cached1
        assert "neighbor2" in cached2


class TestMemoryArtistSearchStore:
    """Tests for MemoryArtistSearchStore."""
    
    def test_get_api_search_missing(self):
        """Test getting search results that don't exist returns None."""
        store = MemoryArtistSearchStore()
        results = store.get_api_search("drake", limit=10, market="US")
        assert results is None
    
    def test_set_and_get_api_search(self):
        """Test setting and getting API search results."""
        store = MemoryArtistSearchStore()
        search_results = [
            {"id": "artist1", "name": "Drake", "image_url": "https://example.com/drake.jpg", "popularity": 95},
            {"id": "artist2", "name": "Drake Bell", "image_url": None, "popularity": 60},
        ]
        
        store.set_api_search("drake", limit=10, market="US", results=search_results)
        
        cached = store.get_api_search("drake", limit=10, market="US")
        
        assert cached is not None
        assert len(cached) == 2
        assert cached[0]["name"] == "Drake"
    
    def test_api_search_case_insensitive(self):
        """Test that search queries are normalized (case-insensitive)."""
        store = MemoryArtistSearchStore()
        search_results = [{"id": "artist1", "name": "Drake", "image_url": None, "popularity": 95}]
        
        store.set_api_search("DRAKE", limit=10, market="US", results=search_results)
        
        # Should be able to retrieve with lowercase
        cached = store.get_api_search("drake", limit=10, market="US")
        assert cached is not None
        assert cached[0]["name"] == "Drake"
    
    def test_api_search_ttl_expiry(self):
        """Test that expired search results are not returned."""
        store = MemoryArtistSearchStore()
        search_results = [{"id": "artist1", "name": "Drake", "image_url": None, "popularity": 95}]
        
        store.set_api_search("drake", limit=10, market="US", results=search_results)
        
        time.sleep(0.01)
        
        cached = store.get_api_search("drake", limit=10, market="US", ttl_seconds=0.001)
        
        assert cached is None
    
    def test_api_search_different_limits(self):
        """Test that different limits produce different cache keys."""
        store = MemoryArtistSearchStore()
        results1 = [{"id": "artist1", "name": "Drake", "image_url": None, "popularity": 95}]
        results2 = [
            {"id": "artist1", "name": "Drake", "image_url": None, "popularity": 95},
            {"id": "artist2", "name": "Drake Bell", "image_url": None, "popularity": 60},
        ]
        
        store.set_api_search("drake", limit=5, market="US", results=results1)
        store.set_api_search("drake", limit=10, market="US", results=results2)
        
        cached1 = store.get_api_search("drake", limit=5, market="US")
        cached2 = store.get_api_search("drake", limit=10, market="US")
        
        assert len(cached1) == 1
        assert len(cached2) == 2
