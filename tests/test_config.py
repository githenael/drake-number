"""Tests for configuration module."""
import os
import pytest
from unittest.mock import patch

from drake_number.config import Config, ConfigError, init_config, get_config, is_production, is_development


class TestConfig:
    """Tests for Config class."""
    
    def test_missing_spotify_client_id(self, monkeypatch):
        """Test that missing SPOTIFY_CLIENT_ID raises ConfigError."""
        monkeypatch.setenv("PROVIDER", "spotify")  # Ensure spotify provider is used
        monkeypatch.delenv("SPOTIFY_CLIENT_ID", raising=False)
        monkeypatch.delenv("SPOTIFY_CLIENT_SECRET", raising=False)
        
        with pytest.raises(ConfigError) as exc_info:
            Config()
        
        assert "SPOTIFY_CLIENT_ID" in str(exc_info.value)
        assert "required" in str(exc_info.value).lower() or "not set" in str(exc_info.value).lower()
    
    def test_missing_spotify_client_secret(self, monkeypatch):
        """Test that missing SPOTIFY_CLIENT_SECRET raises ConfigError."""
        monkeypatch.setenv("PROVIDER", "spotify")
        monkeypatch.setenv("SPOTIFY_CLIENT_ID", "test_id")
        monkeypatch.delenv("SPOTIFY_CLIENT_SECRET", raising=False)
    
        with pytest.raises(ConfigError) as exc_info:
            Config()
        
        assert "SPOTIFY_CLIENT_SECRET" in str(exc_info.value)
        assert "required" in str(exc_info.value).lower() or "not set" in str(exc_info.value).lower()
    
    def test_caches_db_path_priority(self, monkeypatch):
        """Test that cache DB path respects priority: CACHE_DB_URL > SQLITE_PATH > DRAKE_CACHE_PATH > default."""
        monkeypatch.setenv("PROVIDER", "spotify")
        monkeypatch.setenv("SPOTIFY_CLIENT_ID", "test_id")
        monkeypatch.setenv("SPOTIFY_CLIENT_SECRET", "test_secret")
        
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
    
    def test_default_values(self, monkeypatch):
        """Test that optional config has correct defaults."""
        monkeypatch.setenv("PROVIDER", "spotify")
        monkeypatch.setenv("SPOTIFY_CLIENT_ID", "test_id")
        monkeypatch.setenv("SPOTIFY_CLIENT_SECRET", "test_secret")
        monkeypatch.delenv("ENV", raising=False)
        monkeypatch.delenv("RATE_LIMIT_PER_MIN", raising=False)
        monkeypatch.delenv("MAX_DEPTH", raising=False)
        monkeypatch.delenv("MAX_NODES", raising=False)
        monkeypatch.delenv("MAX_TRACKS", raising=False)
        
        config = Config()
        assert config.env == "dev"
        assert config.compute_rate_limit_per_minute == 8  # Default for compute
        assert config.search_rate_limit_per_minute == 60  # Default for search
        assert config.max_depth == 8
        assert config.max_nodes == 50000
        assert config.max_tracks == 400
    
    def test_env_var_override(self, monkeypatch):
        """Test that environment variables override defaults."""
        monkeypatch.setenv("PROVIDER", "spotify")
        monkeypatch.setenv("SPOTIFY_CLIENT_ID", "test_id")
        monkeypatch.setenv("SPOTIFY_CLIENT_SECRET", "test_secret")
        monkeypatch.setenv("ENV", "prod")
        monkeypatch.setenv("RATE_LIMIT_PER_MIN", "20")  # Sets compute_rate_limit_per_minute
        monkeypatch.setenv("MAX_DEPTH", "10")
        monkeypatch.setenv("MAX_NODES", "100000")
        monkeypatch.setenv("MAX_TRACKS", "500")
        
        config = Config()
        assert config.env == "prod"
        assert config.compute_rate_limit_per_minute == 20  # RATE_LIMIT_PER_MIN sets this
        assert config.max_depth == 10
        assert config.max_nodes == 100000
        assert config.max_tracks == 500
    
    def test_invalid_env_value(self, monkeypatch):
        """Test that invalid ENV value raises ConfigError."""
        monkeypatch.setenv("PROVIDER", "spotify")
        monkeypatch.setenv("SPOTIFY_CLIENT_ID", "test_id")
        monkeypatch.setenv("SPOTIFY_CLIENT_SECRET", "test_secret")
        monkeypatch.setenv("ENV", "invalid")
        
        with pytest.raises(ConfigError) as exc_info:
            Config()
        
        assert "ENV" in str(exc_info.value)
        assert "dev" in str(exc_info.value) or "prod" in str(exc_info.value)
    
    def test_invalid_int_values(self, monkeypatch):
        """Test that invalid integer values use defaults with warnings."""
        monkeypatch.setenv("PROVIDER", "spotify")
        monkeypatch.setenv("SPOTIFY_CLIENT_ID", "test_id")
        monkeypatch.setenv("SPOTIFY_CLIENT_SECRET", "test_secret")
        monkeypatch.setenv("RATE_LIMIT_PER_MIN", "not_a_number")
        monkeypatch.setenv("MAX_DEPTH", "abc")
        
        config = Config()
        # Should use defaults
        assert config.compute_rate_limit_per_minute == 8  # Default for compute
        assert config.max_depth == 8
    
    def test_int_bounds_enforcement(self, monkeypatch):
        """Test that integer values are clamped to min/max bounds."""
        monkeypatch.setenv("SPOTIFY_CLIENT_ID", "test_id")
        monkeypatch.setenv("SPOTIFY_CLIENT_SECRET", "test_secret")
        monkeypatch.setenv("MAX_DEPTH", "100")  # Above max of 20
        monkeypatch.setenv("RATE_LIMIT_PER_MIN", "0")  # Below min of 1
        
        config = Config()
        # Should be clamped
        assert config.max_depth == 20  # Clamped to max
        assert config.compute_rate_limit_per_minute == 1  # Clamped to min


class TestInitConfig:
    """Tests for init_config function."""
    
    def test_init_config_success(self, monkeypatch):
        """Test successful config initialization."""
        monkeypatch.setenv("PROVIDER", "spotify")  # Ensure spotify provider is used
        monkeypatch.setenv("SPOTIFY_CLIENT_ID", "test_id")
        monkeypatch.setenv("SPOTIFY_CLIENT_SECRET", "test_secret")
        
        config = init_config()
        assert config is not None
        assert config.spotify_client_id == "test_id"
        assert config.spotify_client_secret == "test_secret"
    
    def test_init_config_failure(self, monkeypatch):
        """Test that init_config raises ConfigError on missing required vars."""
        monkeypatch.setenv("PROVIDER", "spotify")
        monkeypatch.delenv("SPOTIFY_CLIENT_ID", raising=False)
        monkeypatch.delenv("SPOTIFY_CLIENT_SECRET", raising=False)
    
        with pytest.raises(ConfigError):
            init_config()
    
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
        monkeypatch.setenv("PROVIDER", "spotify")
        monkeypatch.setenv("SPOTIFY_CLIENT_ID", "test_id")
        monkeypatch.setenv("SPOTIFY_CLIENT_SECRET", "test_secret")
    
        config1 = init_config()
        config2 = get_config()
    
        assert config1 is config2
        assert config2.spotify_client_id == "test_id"


class TestEnvHelpers:
    """Tests for is_production and is_development helpers."""
    
    def test_is_production_true(self, monkeypatch):
        """Test is_production returns True when ENV=prod."""
        monkeypatch.setenv("PROVIDER", "spotify")
        monkeypatch.setenv("SPOTIFY_CLIENT_ID", "test_id")
        monkeypatch.setenv("SPOTIFY_CLIENT_SECRET", "test_secret")
        monkeypatch.setenv("ENV", "prod")
        
        # Clear existing config
        import drake_number.config
        drake_number.config._config = None
        
        init_config()
        assert is_production() is True
        assert is_development() is False
    
    def test_is_development_true(self, monkeypatch):
        """Test is_development returns True when ENV=dev."""
        monkeypatch.setenv("PROVIDER", "spotify")
        monkeypatch.setenv("SPOTIFY_CLIENT_ID", "test_id")
        monkeypatch.setenv("SPOTIFY_CLIENT_SECRET", "test_secret")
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

