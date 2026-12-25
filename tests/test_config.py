"""Tests for configuration module."""
import os
import pytest
from unittest.mock import patch

from drake_number.config import Config, ConfigError, init_config, get_config, is_production, is_development


class TestConfig:
    """Tests for Config class."""
    
    @pytest.mark.parametrize("value, provider", [
        (None, "musicbrainz"), ("mock", "mock"),
        ("spotify", "musicbrainz"),  # an older deployment's setting, with or without its keys
    ])
    def test_needs_no_keys(self, monkeypatch, value, provider):
        for name in ("PROVIDER", "SPOTIFY_CLIENT_ID", "SPOTIFY_CLIENT_SECRET"):
            monkeypatch.delenv(name, raising=False)
        if value:
            monkeypatch.setenv("PROVIDER", value)
        assert Config().provider == provider

    def test_unknown_provider_is_refused(self, monkeypatch):
        monkeypatch.setenv("PROVIDER", "napster")
        with pytest.raises(ConfigError):
            Config()

    def test_caches_db_path_priority(self, monkeypatch):
        """Test that cache DB path respects priority: CACHE_DB_URL > SQLITE_PATH > DRAKE_CACHE_PATH > default."""
        
        # Test CACHE_DB_URL takes precedence
        monkeypatch.setenv("CACHE_DB_URL", "/path/to/cache_url.db")
        monkeypatch.setenv("SQLITE_PATH", "/path/to/sqlite.db")
        monkeypatch.setenv("DRAKE_CACHE_PATH", "/path/to/drake.db")
        
        config = Config()
        assert config.cache_db_path == "/path/to/cache_url.db"
        
        # Test SQLITE_PATH when CACHE_DB_URL not set
        monkeypatch.delenv("CACHE_DB_URL", raising=False)
        config = Config()
        assert config.cache_db_path == "/path/to/sqlite.db"
        
        # Test DRAKE_CACHE_PATH when others not set
        monkeypatch.delenv("SQLITE_PATH", raising=False)
        config = Config()
        assert config.cache_db_path == "/path/to/drake.db"
        
        # Test default when none set
        monkeypatch.delenv("DRAKE_CACHE_PATH", raising=False)
        config = Config()
        assert config.cache_db_path == "drake_cache.sqlite"
    
    def test_invalid_env_value(self, monkeypatch):
        """Test that invalid ENV value raises ConfigError."""
        monkeypatch.setenv("ENV", "invalid")
        
        with pytest.raises(ConfigError) as exc_info:
            Config()
        
        assert "ENV" in str(exc_info.value)
        assert "dev" in str(exc_info.value) or "prod" in str(exc_info.value)
    

class TestInitConfig:
    """Tests for init_config function."""
    
    def test_init_config_success(self, monkeypatch):
        """Test successful config initialization."""
        
        config = init_config()
        assert config is not None
    
    def test_get_config_before_init(self):
        """Test that get_config raises ConfigError if not initialized."""
        # Clear any existing config
        import drake_number.config
        drake_number.config._config = None
        
        with pytest.raises(ConfigError) as exc_info:
            get_config()
        
        assert "not initialized" in str(exc_info.value).lower()
    
    def test_get_config_after_init(self, monkeypatch):
        """Test that get_config returns config after init."""
    
        config1 = init_config()
        config2 = get_config()
    
        assert config1 is config2


class TestEnvHelpers:
    """Tests for is_production and is_development helpers."""
    
    def test_is_production_true(self, monkeypatch):
        """Test is_production returns True when ENV=prod."""
        monkeypatch.setenv("ENV", "prod")
        
        # Clear existing config
        import drake_number.config
        drake_number.config._config = None
        
        init_config()
        assert is_production() is True
        assert is_development() is False
    
    def test_is_development_true(self, monkeypatch):
        """Test is_development returns True when ENV=dev."""
        monkeypatch.setenv("ENV", "dev")
        
        # Clear existing config
        import drake_number.config
        drake_number.config._config = None
        
        init_config()
        assert is_production() is False
        assert is_development() is True
    
    def test_is_development_default(self, monkeypatch):
        """Test is_development defaults to True when config not initialized."""
        # Clear existing config
        import drake_number.config
        drake_number.config._config = None
        
        # Should default to True (dev mode) if not initialized
        assert is_development() is True
        assert is_production() is False

