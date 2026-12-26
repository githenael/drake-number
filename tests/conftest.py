"""Shared test setup."""
import pytest
import requests

from drake_number import api, musicbrainz


@pytest.fixture(autouse=True)
def own_database(tmp_path, monkeypatch):
    """Give every test its own empty database file, and a new game."""
    for name in ("CACHE_DB_URL", "SQLITE_PATH"):  # both outrank DRAKE_CACHE_PATH
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("DRAKE_CACHE_PATH", str(tmp_path / "found.sqlite"))
    monkeypatch.setattr(api, "_current_game", None)


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Fail at once if a test reaches a real website."""
    def blocked(*args, **kwargs):
        raise RuntimeError("Test tried to use the network")

    monkeypatch.setattr(requests, "get", blocked)


@pytest.fixture(autouse=True)
def no_shipped_data(tmp_path, monkeypatch):
    """Start without the shipped MusicBrainz file, so its contents can't change results."""
    monkeypatch.setattr(musicbrainz, "DATA_FILE", tmp_path / "musicbrainz.json")
    musicbrainz.shipped.cache_clear()
    yield
    musicbrainz.shipped.cache_clear()
