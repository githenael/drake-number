"""Shared test setup."""
import pytest

from drake_number import cache, musicbrainz, provider, spotify_client, storage_factory


@pytest.fixture(autouse=True)
def isolated_cache(tmp_path, monkeypatch):
    """Give every test its own empty cache file.

    Without this, tests share one database and depend on run order. An
    in-memory database doesn't work here: the cache opens a new connection for
    each call, and every new ":memory:" connection starts with no tables.
    """
    for name in ("CACHE_DB_URL", "SQLITE_PATH"):  # both outrank DRAKE_CACHE_PATH
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("DRAKE_CACHE_PATH", str(tmp_path / "cache.sqlite"))
    monkeypatch.setattr(cache, "_schema_initialized", False)
    cache.init_cache()
    # These remember the database path they were first created with.
    for name in ("_result_store", "_neighbor_store", "_artist_search_store"):
        monkeypatch.setattr(storage_factory, name, None)


@pytest.fixture(autouse=True)
def no_shared_provider(monkeypatch):
    """Undo any provider a test sets up, so the next test doesn't inherit it."""
    for name in ("_search_artist_fn", "_get_artist_fn",
                 "_get_artist_neighbors_fn", "_get_tracks_batch_fn"):
        monkeypatch.setattr(provider, name, None)


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Fail at once if a test reaches the real Spotify API without a mock."""
    def blocked(*args, **kwargs):
        raise RuntimeError("Test tried to call the real Spotify API")

    monkeypatch.setattr(spotify_client.requests, "get", blocked)
    monkeypatch.setattr(spotify_client.requests, "post", blocked)


@pytest.fixture(autouse=True)
def no_shipped_data(tmp_path, monkeypatch):
    """Start without the shipped MusicBrainz file, so its contents can't change results."""
    monkeypatch.setattr(musicbrainz, "DATA_FILE", tmp_path / "musicbrainz.json")
    musicbrainz.shipped.cache_clear()
    yield
    musicbrainz.shipped.cache_clear()
