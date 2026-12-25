"""Configuration module for drake-number.

Loads and validates environment variables at startup.
Fails fast with clear error messages if required configuration is missing.
"""
import logging
import os
from typing import Optional

from dotenv import load_dotenv


logger = logging.getLogger(__name__)


class ConfigError(Exception):
    """Raised when required configuration is missing or invalid."""
    pass


class Config:
    """Application configuration loaded from environment variables."""
    
    # Required configuration
    cache_db_path: str  # Either SQLITE_PATH or CACHE_DB_URL (treated as SQLite path)
    provider: str  # musicbrainz|mock (read from PROVIDER env var)
    
    # Optional configuration with defaults
    env: str = "dev"  # dev|prod (read from APP_ENV or ENV env var)

    def __init__(self, env_file: Optional[str] = None):
        """
        Initialize configuration from environment variables.
        
        Args:
            env_file: Optional path to .env file to load first.
        
        Raises:
            ConfigError: If required configuration is missing or invalid.
        """
        # Load .env file if specified
        if env_file:
            load_dotenv(env_file, override=True)
            logger.info(f"Loaded environment from: {env_file}")
        else:
            load_dotenv()
        
        provider = os.getenv("PROVIDER", "musicbrainz").lower().strip()
        if provider == "spotify":  # what older deployments set; the site no longer uses Spotify
            provider = "musicbrainz"
        if provider not in ("musicbrainz", "mock"):
            raise ConfigError(f"Invalid PROVIDER value: {provider}. Must be 'musicbrainz' or 'mock'.")
        self.provider = provider

        # Cache DB path: CACHE_DB_URL takes precedence, then SQLITE_PATH, then DRAKE_CACHE_PATH, then default
        cache_db_url = os.getenv("CACHE_DB_URL")
        sqlite_path = os.getenv("SQLITE_PATH")
        drake_cache_path = os.getenv("DRAKE_CACHE_PATH")
        
        if cache_db_url:
            # For now, treat CACHE_DB_URL as a SQLite path (could be extended to support other DB URLs)
            self.cache_db_path = cache_db_url
        elif sqlite_path:
            self.cache_db_path = sqlite_path
        elif drake_cache_path:
            self.cache_db_path = drake_cache_path
        else:
            # Default fallback
            self.cache_db_path = "drake_cache.sqlite"
            logger.warning(
                "No cache DB path specified. Using default: drake_cache.sqlite. "
                "Set CACHE_DB_URL, SQLITE_PATH, or DRAKE_CACHE_PATH to customize."
            )
        
        # Load optional configuration
        # Use APP_ENV to avoid conflict with system ENV variable (which can be /etc/profile)
        env_str = os.getenv("APP_ENV") or os.getenv("ENV", "dev")
        # Only validate if it looks like a real dev/prod value (short string, not a file path)
        env_str = env_str.lower().strip()
        if env_str not in ("dev", "prod"):
            # If it's a long string (likely a file path like /etc/profile), ignore it and use default
            if len(env_str) > 10:
                env_str = "dev"
                logger.warning(
                    f"ENV or APP_ENV contains invalid value (likely system ENV=/etc/profile). "
                    f"Defaulting to 'dev'. Set APP_ENV='prod' for production."
                )
            else:
                raise ConfigError(
                    f"Invalid ENV/APP_ENV value: {env_str}. Must be 'dev' or 'prod'. "
                    f"Use APP_ENV environment variable to avoid conflicts."
                )
        self.env = env_str
        
        self._log_configuration()

    def _log_configuration(self) -> None:
        """Log effective configuration on startup."""
        logger.info("=" * 60)
        logger.info("Drake Number Configuration")
        logger.info("=" * 60)
        logger.info(f"Environment: {self.env.upper()}")
        logger.info(f"Provider: {self.provider.upper()}")
        logger.info(f"Cache DB Path: {self.cache_db_path}")
        logger.info("=" * 60)


# Global config instance (initialized on import or via init_config)
_config: Optional[Config] = None


def init_config(env_file: Optional[str] = None) -> Config:
    """
    Initialize the global configuration.
    
    Args:
        env_file: Optional path to .env file to load.
    
    Returns:
        The initialized Config instance.
    
    Raises:
        ConfigError: If required configuration is missing or invalid.
    """
    global _config
    _config = Config(env_file=env_file)
    return _config


def get_config() -> Config:
    """
    Get the global configuration instance.
    
    Returns:
        The global Config instance.
    
    Raises:
        ConfigError: If configuration has not been initialized.
    """
    if _config is None:
        raise ConfigError(
            "Configuration not initialized. Call init_config() first."
        )
    return _config


def is_production() -> bool:
    """Check if running in production mode."""
    try:
        return get_config().env == "prod"
    except ConfigError:
        return False


def is_development() -> bool:
    """Check if running in development mode."""
    try:
        return get_config().env == "dev"
    except ConfigError:
        return True  # Default to dev if not initialized

