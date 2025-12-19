"""Tests for Spotify credential profile functionality."""
import os
import pytest

from drake_number.config import Config, ConfigError, init_config


class TestSpotifyProfiles:
    """Tests for Spotify credential profile selection."""
    
    def test_primary_profile_default(self, monkeypatch):
        """Test that primary profile is used by default."""
        monkeypatch.setenv("PROVIDER", "spotify")
        monkeypatch.setenv("SPOTIFY_CLIENT_ID_PRIMARY", "primary_id")
        monkeypatch.setenv("SPOTIFY_CLIENT_SECRET_PRIMARY", "primary_secret")
        monkeypatch.delenv("SPOTIFY_PROFILE", raising=False)
    
        config = Config()
        assert config.spotify_profile == "primary"
        assert config.spotify_client_id == "primary_id"
        assert config.spotify_client_secret == "primary_secret"
    
    def test_primary_profile_explicit(self, monkeypatch):
        """Test that primary profile can be explicitly set."""
        monkeypatch.setenv("PROVIDER", "spotify")
        monkeypatch.setenv("SPOTIFY_PROFILE", "primary")
        monkeypatch.setenv("SPOTIFY_CLIENT_ID_PRIMARY", "primary_id")
        monkeypatch.setenv("SPOTIFY_CLIENT_SECRET_PRIMARY", "primary_secret")
    
        config = Config()
        assert config.spotify_profile == "primary"
        assert config.spotify_client_id == "primary_id"
        assert config.spotify_client_secret == "primary_secret"
    
    def test_secondary_profile(self, monkeypatch):
        """Test that secondary profile can be selected."""
        monkeypatch.setenv("PROVIDER", "spotify")
        monkeypatch.setenv("SPOTIFY_PROFILE", "secondary")
        monkeypatch.setenv("SPOTIFY_CLIENT_ID_SECONDARY", "secondary_id")
        monkeypatch.setenv("SPOTIFY_CLIENT_SECRET_SECONDARY", "secondary_secret")
    
        config = Config()
        assert config.spotify_profile == "secondary"
        assert config.spotify_client_id == "secondary_id"
        assert config.spotify_client_secret == "secondary_secret"
    
    def test_primary_profile_legacy_fallback(self, monkeypatch):
        """Test that primary profile falls back to legacy SPOTIFY_CLIENT_ID if _PRIMARY not set."""
        monkeypatch.setenv("PROVIDER", "spotify")
        monkeypatch.setenv("SPOTIFY_PROFILE", "primary")
        monkeypatch.delenv("SPOTIFY_CLIENT_ID_PRIMARY", raising=False)
        monkeypatch.delenv("SPOTIFY_CLIENT_SECRET_PRIMARY", raising=False)
        monkeypatch.setenv("SPOTIFY_CLIENT_ID", "legacy_id")
        monkeypatch.setenv("SPOTIFY_CLIENT_SECRET", "legacy_secret")
    
        config = Config()
        assert config.spotify_profile == "primary"
        assert config.spotify_client_id == "legacy_id"
        assert config.spotify_client_secret == "legacy_secret"
    
    def test_primary_profile_prefers_primary_over_legacy(self, monkeypatch):
        """Test that _PRIMARY credentials are preferred over legacy when both exist."""
        monkeypatch.setenv("PROVIDER", "spotify")
        monkeypatch.setenv("SPOTIFY_PROFILE", "primary")
        monkeypatch.setenv("SPOTIFY_CLIENT_ID_PRIMARY", "primary_id")
        monkeypatch.setenv("SPOTIFY_CLIENT_SECRET_PRIMARY", "primary_secret")
        monkeypatch.setenv("SPOTIFY_CLIENT_ID", "legacy_id")
        monkeypatch.setenv("SPOTIFY_CLIENT_SECRET", "legacy_secret")
    
        config = Config()
        assert config.spotify_profile == "primary"
        assert config.spotify_client_id == "primary_id"  # Should use _PRIMARY, not legacy
        assert config.spotify_client_secret == "primary_secret"
    
    def test_secondary_profile_requires_secondary_creds(self, monkeypatch):
        """Test that secondary profile requires _SECONDARY credentials (no fallback)."""
        monkeypatch.setenv("PROVIDER", "spotify")
        monkeypatch.setenv("SPOTIFY_PROFILE", "secondary")
        monkeypatch.delenv("SPOTIFY_CLIENT_ID_SECONDARY", raising=False)
        monkeypatch.delenv("SPOTIFY_CLIENT_SECRET_SECONDARY", raising=False)
        monkeypatch.setenv("SPOTIFY_CLIENT_ID", "legacy_id")
        monkeypatch.setenv("SPOTIFY_CLIENT_SECRET", "legacy_secret")
    
        with pytest.raises(ConfigError) as exc_info:
            Config()
        
        assert "SPOTIFY_CLIENT_ID_SECONDARY" in str(exc_info.value)
        assert "required" in str(exc_info.value).lower() or "not set" in str(exc_info.value).lower()
    
    def test_invalid_profile_value(self, monkeypatch):
        """Test that invalid SPOTIFY_PROFILE value raises ConfigError."""
        monkeypatch.setenv("SPOTIFY_PROFILE", "invalid")
        monkeypatch.setenv("SPOTIFY_CLIENT_ID", "test_id")
        monkeypatch.setenv("SPOTIFY_CLIENT_SECRET", "test_secret")
        
        with pytest.raises(ConfigError) as exc_info:
            Config()
        
        assert "SPOTIFY_PROFILE" in str(exc_info.value)
        assert "primary" in str(exc_info.value)
        assert "secondary" in str(exc_info.value)
    
    def test_missing_primary_credentials(self, monkeypatch):
        """Test that missing primary credentials raises ConfigError."""
        monkeypatch.setenv("PROVIDER", "spotify")
        monkeypatch.setenv("SPOTIFY_PROFILE", "primary")
        monkeypatch.delenv("SPOTIFY_CLIENT_ID_PRIMARY", raising=False)
        monkeypatch.delenv("SPOTIFY_CLIENT_SECRET_PRIMARY", raising=False)
        monkeypatch.delenv("SPOTIFY_CLIENT_ID", raising=False)
        monkeypatch.delenv("SPOTIFY_CLIENT_SECRET", raising=False)
    
        with pytest.raises(ConfigError) as exc_info:
            Config()
        
        assert "SPOTIFY_CLIENT_ID" in str(exc_info.value)
        assert "required" in str(exc_info.value).lower() or "not set" in str(exc_info.value).lower()
    
    def test_missing_secondary_credentials(self, monkeypatch):
        """Test that missing secondary credentials raises ConfigError."""
        monkeypatch.setenv("PROVIDER", "spotify")
        monkeypatch.setenv("SPOTIFY_PROFILE", "secondary")
        monkeypatch.delenv("SPOTIFY_CLIENT_ID_SECONDARY", raising=False)
        monkeypatch.delenv("SPOTIFY_CLIENT_SECRET_SECONDARY", raising=False)
    
        with pytest.raises(ConfigError) as exc_info:
            Config()
        
        assert "SPOTIFY_CLIENT_ID_SECONDARY" in str(exc_info.value)
        assert "required" in str(exc_info.value).lower() or "not set" in str(exc_info.value).lower()
    
    def test_profile_logging(self, monkeypatch, caplog):
        """Test that profile is logged on startup (without secrets)."""
        import logging
        caplog.set_level(logging.INFO)
    
        monkeypatch.setenv("PROVIDER", "spotify")
        monkeypatch.setenv("SPOTIFY_PROFILE", "secondary")
        monkeypatch.setenv("SPOTIFY_CLIENT_ID_SECONDARY", "secondary_id_12345")
        monkeypatch.setenv("SPOTIFY_CLIENT_SECRET_SECONDARY", "secondary_secret_67890")
        monkeypatch.setenv("CACHE_DB_URL", "/test/cache.db")
        
        config = Config()
        
        # Check that profile is logged
        log_messages = [record.message for record in caplog.records]
        assert any("Spotify Profile: SECONDARY" in msg for msg in log_messages)
        assert any("secondary_id_12345"[:8] in msg for msg in log_messages)
        # Verify full secret is NOT logged
        assert not any("secondary_secret_67890" in msg for msg in log_messages)
        
        # Verify init_config also logs profile
        import drake_number.config
        drake_number.config._config = None
        caplog.clear()
        
        init_config()
        log_messages = [record.message for record in caplog.records]
        assert any("Spotify Profile: SECONDARY" in msg for msg in log_messages)

