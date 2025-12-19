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
    spotify_client_id: str
    spotify_client_secret: str
    cache_db_path: str  # Either SQLITE_PATH or CACHE_DB_URL (treated as SQLite path)
    spotify_profile: str  # primary|secondary (read from SPOTIFY_PROFILE env var)
    provider: str  # spotify|mock (read from PROVIDER env var)
    
    # Optional configuration with defaults
    env: str = "dev"  # dev|prod (read from APP_ENV or ENV env var)
    rate_limit_per_minute: int = 10  # Per-IP rate limit for compute endpoint
    max_depth: int = 8  # Server-side cap for max_depth
    max_nodes: int = 50000  # Server-side cap for max_nodes
    max_tracks: int = 400  # Server-side cap for max_tracks
    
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
        
        # Load provider selection (default: spotify)
        provider = os.getenv("PROVIDER", "spotify").lower().strip()
        if provider not in ("spotify", "mock"):
            raise ConfigError(
                f"Invalid PROVIDER value: {provider}. Must be 'spotify' or 'mock'."
            )
        self.provider = provider
        
        # Load Spotify profile selection (default: primary)
        profile = os.getenv("SPOTIFY_PROFILE", "primary").lower().strip()
        if profile not in ("primary", "secondary"):
            raise ConfigError(
                f"Invalid SPOTIFY_PROFILE value: {profile}. Must be 'primary' or 'secondary'."
            )
        self.spotify_profile = profile
        
        # Load Spotify credentials based on selected profile (only required if provider is spotify)
        if provider == "spotify":
            if profile == "primary":
                # Primary profile: try _PRIMARY suffix first, then fallback to legacy SPOTIFY_CLIENT_ID
                client_id_key = "SPOTIFY_CLIENT_ID_PRIMARY"
                client_secret_key = "SPOTIFY_CLIENT_SECRET_PRIMARY"
                # Fallback to legacy names for backward compatibility
                if not os.getenv(client_id_key):
                    client_id_key = "SPOTIFY_CLIENT_ID"
                    client_secret_key = "SPOTIFY_CLIENT_SECRET"
            else:  # secondary
                client_id_key = "SPOTIFY_CLIENT_ID_SECONDARY"
                client_secret_key = "SPOTIFY_CLIENT_SECRET_SECONDARY"
            
            self.spotify_client_id = self._get_required(client_id_key)
            self.spotify_client_secret = self._get_required(client_secret_key)
        else:  # mock provider - use dummy values
            self.spotify_client_id = "mock_client_id"
            self.spotify_client_secret = "mock_client_secret"
        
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
        
        # Rate limits (per minute per IP) - separate for each endpoint
        # Defaults: search=60, compute=8 (conservative to stay under Spotify's ~180 req/min limit)
        # Legacy support: RATE_LIMIT_PER_MIN maps to compute limit for backward compatibility
        legacy_rate_limit = os.getenv("RATE_LIMIT_PER_MIN")
        if legacy_rate_limit is not None and legacy_rate_limit.isdigit():
            legacy_value = int(legacy_rate_limit)
            # Clamp to valid range [1, 180] before using as default
            compute_default = max(1, min(180, legacy_value))
        else:
            compute_default = 8
        
        self.search_rate_limit_per_minute = self._get_int(
            "SEARCH_RATE_LIMIT_PER_MIN",
            default=60,
            min_value=1,
            max_value=180,  # Conservative cap based on Spotify's ~180 req/min limit
        )
        self.compute_rate_limit_per_minute = self._get_int(
            "COMPUTE_RATE_LIMIT_PER_MIN",
            default=compute_default,
            min_value=1,
            max_value=180,  # Conservative cap based on Spotify's ~180 req/min limit
        )
        
        # Server-side caps
        self.max_depth = self._get_int(
            "MAX_DEPTH",
            default=8,
            min_value=1,
            max_value=20,
        )
        
        self.max_nodes = self._get_int(
            "MAX_NODES",
            default=50000,
            min_value=1,
            max_value=1000000,
        )
        
        self.max_tracks = self._get_int(
            "MAX_TRACKS",
            default=400,
            min_value=1,
            max_value=1000,
        )
        
        # Concurrency limits
        self.max_concurrent_compute = self._get_int(
            "MAX_CONCURRENT_COMPUTE",
            default=2,
            min_value=1,
            max_value=100,
        )
        
        # Log effective configuration on startup
        self._log_configuration()
    
    def _get_required(self, var_name: str) -> str:
        """Get a required environment variable."""
        value = os.getenv(var_name)
        if not value or not value.strip():
            raise ConfigError(
                f"Required environment variable {var_name} is not set. "
                f"Please set {var_name} in your environment or .env file."
            )
        return value.strip()
    
    def _get_int(
        self, 
        var_name: str, 
        default: int,
        min_value: Optional[int] = None,
        max_value: Optional[int] = None,
    ) -> int:
        """Get an optional integer environment variable with validation."""
        value_str = os.getenv(var_name)
        if not value_str:
            return default
        
        try:
            value = int(value_str)
        except ValueError:
            logger.warning(
                f"Invalid integer value for {var_name}: {value_str}. Using default: {default}"
            )
            return default
        
        if min_value is not None and value < min_value:
            logger.warning(
                f"Value for {var_name} ({value}) is below minimum ({min_value}). "
                f"Using minimum: {min_value}"
            )
            return min_value
        
        if max_value is not None and value > max_value:
            logger.warning(
                f"Value for {var_name} ({value}) is above maximum ({max_value}). "
                f"Using maximum: {max_value}"
            )
            return max_value
        
        return value
    
    def _log_configuration(self) -> None:
        """Log effective configuration on startup."""
        logger.info("=" * 60)
        logger.info("Drake Number Configuration")
        logger.info("=" * 60)
        logger.info(f"Environment: {self.env.upper()}")
        logger.info(f"Provider: {self.provider.upper()}")
        if self.provider == "spotify":
            logger.info(f"Spotify Profile: {self.spotify_profile.upper()}")
            logger.info(f"Spotify Client ID: {self.spotify_client_id[:8]}...")  # Only show first 8 chars for security
        logger.info(f"Cache DB Path: {self.cache_db_path}")
        logger.info("")
        logger.info("Rate Limits (per IP):")
        logger.info(f"  Search endpoint: {self.search_rate_limit_per_minute} requests/minute")
        logger.info(f"  Compute endpoint: {self.compute_rate_limit_per_minute} requests/minute")
        logger.info("")
        logger.info("Server-Side Caps:")
        logger.info(f"  MAX_DEPTH: {self.max_depth}")
        logger.info(f"  MAX_NODES: {self.max_nodes}")
        logger.info(f"  MAX_TRACKS: {self.max_tracks}")
        logger.info("")
        logger.info("Concurrency Limits:")
        logger.info(f"  MAX_CONCURRENT_COMPUTE: {self.max_concurrent_compute}")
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

