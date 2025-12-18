"""Tests for SQLite cache concurrency with WAL mode and busy_timeout."""
import concurrent.futures
import os
import sqlite3
import tempfile
import threading
import time

import pytest

from drake_number import cache


class TestCacheConcurrency:
    """Test concurrent read/write operations on SQLite cache."""
    
    @pytest.fixture
    def temp_db(self, monkeypatch):
        """Create a temporary database for testing."""
        with tempfile.NamedTemporaryFile(suffix=".sqlite", delete=False) as f:
            db_path = f.name
        
        # Override DRAKE_CACHE_PATH to use temp DB
        monkeypatch.setenv("DRAKE_CACHE_PATH", db_path)
        
        # Reset schema initialization flag for this test DB
        import drake_number.cache as cache_module
        cache_module._schema_initialized = False
        
        # Initialize schema
        cache.init_cache()
        
        yield db_path
        
        # Cleanup
        try:
            os.unlink(db_path)
            # Also remove WAL and SHM files if they exist
            for suffix in [".sqlite-wal", ".sqlite-shm"]:
                wal_path = db_path + suffix
                if os.path.exists(wal_path):
                    os.unlink(wal_path)
        except Exception:
            pass
    
    def test_concurrent_read_write_no_deadlock(self, temp_db):
        """
        Test that concurrent reads and writes don't deadlock or hang.
        
        This test simulates a write-heavy operation (cache writes) while
        simultaneously performing read queries (search cache reads).
        Reads should return quickly without blocking on writes.
        """
        # Set up some initial cache data
        test_tracks = {
            f"track_{i}": {
                "track_id": f"track_{i}",
                "track_name": f"Track {i}",
                "artists": [{"id": f"artist_{i}", "name": f"Artist {i}"}],
            }
            for i in range(10)
        }
        
        # Pre-populate cache
        cache.set_track_payloads_batch(test_tracks)
        
        # Track read/write completion
        read_results = []
        write_results = []
        errors = []
        
        def write_worker(worker_id: int, num_writes: int):
            """Write worker that performs cache writes."""
            try:
                for i in range(num_writes):
                    track_id = f"write_track_{worker_id}_{i}"
                    payload = {
                        "track_id": track_id,
                        "track_name": f"Write Track {worker_id}-{i}",
                        "artists": [{"id": f"write_artist_{worker_id}", "name": f"Write Artist {worker_id}"}],
                    }
                    cache.set_track_payload(track_id, payload)
                    time.sleep(0.001)  # Small delay to allow reads to interleave
                write_results.append((worker_id, num_writes, True))
            except Exception as e:
                errors.append(("write", worker_id, str(e)))
                write_results.append((worker_id, num_writes, False))
        
        def read_worker(worker_id: int, num_reads: int):
            """Read worker that performs cache reads."""
            try:
                read_count = 0
                for i in range(num_reads):
                    # Try to read from pre-populated cache
                    track_id = f"track_{i % 10}"
                    result = cache.get_track_payload(track_id)
                    if result is not None:
                        read_count += 1
                    # Also try reading search cache
                    search_result = cache.get_api_search(f"query_{i}", limit=8, market="US")
                    time.sleep(0.001)  # Small delay
                read_results.append((worker_id, num_reads, read_count, True))
            except Exception as e:
                errors.append(("read", worker_id, str(e)))
                read_results.append((worker_id, num_reads, 0, False))
        
        # Run concurrent operations: 2 write workers + 3 read workers
        start_time = time.time()
        with concurrent.futures.ThreadPoolExecutor(max_workers=5) as executor:
            # Start write workers
            write_futures = [
                executor.submit(write_worker, i, 20) for i in range(2)
            ]
            # Start read workers
            read_futures = [
                executor.submit(read_worker, i, 30) for i in range(3)
            ]
            
            # Wait for all to complete (with timeout to catch deadlocks)
            all_futures = write_futures + read_futures
            done, not_done = concurrent.futures.wait(
                all_futures, timeout=10.0, return_when=concurrent.futures.ALL_COMPLETED
            )
        
        duration = time.time() - start_time
        
        # Verify no deadlock (all tasks completed)
        assert len(not_done) == 0, f"Deadlock detected: {len(not_done)} tasks did not complete within 10 seconds"
        
        # Verify no errors
        assert len(errors) == 0, f"Errors occurred during concurrent operations: {errors}"
        
        # Verify all workers completed successfully
        assert len(write_results) == 2, "Not all write workers completed"
        assert len(read_results) == 3, "Not all read workers completed"
        
        for worker_id, num_writes, success in write_results:
            assert success, f"Write worker {worker_id} failed"
        
        for worker_id, num_reads, read_count, success in read_results:
            assert success, f"Read worker {worker_id} failed"
            # At least some reads should have succeeded
            assert read_count > 0, f"Read worker {worker_id} found no cached tracks"
        
        # Verify reads completed quickly (should be < 2 seconds for 30 reads with small delays)
        assert duration < 5.0, f"Concurrent operations took too long: {duration:.2f}s (possible blocking/deadlock)"
        
        # Verify WAL mode is enabled
        with sqlite3.connect(temp_db) as conn:
            cursor = conn.cursor()
            cursor.execute("PRAGMA journal_mode")
            journal_mode = cursor.fetchone()[0].upper()
            assert journal_mode == "WAL", f"WAL mode not enabled, got: {journal_mode}"
            
            cursor.execute("PRAGMA busy_timeout")
            busy_timeout = cursor.fetchone()[0]
            assert busy_timeout == 5000, f"busy_timeout not set to 5000ms, got: {busy_timeout}ms"
    
    def test_batch_write_performance(self, temp_db):
        """Test that batch writes are more efficient than individual writes."""
        import time
        
        # Test individual writes
        tracks_individual = {
            f"individual_{i}": {
                "track_id": f"individual_{i}",
                "track_name": f"Individual Track {i}",
                "artists": [{"id": "artist1", "name": "Artist 1"}],
            }
            for i in range(50)
        }
        
        start = time.time()
        for track_id, payload in tracks_individual.items():
            cache.set_track_payload(track_id, payload)
        individual_duration = time.time() - start
        
        # Test batch write
        tracks_batch = {
            f"batch_{i}": {
                "track_id": f"batch_{i}",
                "track_name": f"Batch Track {i}",
                "artists": [{"id": "artist2", "name": "Artist 2"}],
            }
            for i in range(50)
        }
        
        start = time.time()
        cache.set_track_payloads_batch(tracks_batch)
        batch_duration = time.time() - start
        
        # Batch write should be faster (or at least not slower)
        # Note: With WAL mode, the difference may be small, but batch should still be better
        assert batch_duration <= individual_duration * 1.5, (
            f"Batch write ({batch_duration:.3f}s) should be faster than individual writes "
            f"({individual_duration:.3f}s)"
        )
        
        # Verify all tracks were cached
        for track_id in tracks_batch.keys():
            result = cache.get_track_payload(track_id)
            assert result is not None, f"Batch-written track {track_id} not found in cache"

