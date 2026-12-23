"""Configuration management for BrainRotGuard."""

import logging
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

logger = logging.getLogger(__name__)


def expand_env_vars(value: Any) -> Any:
    """Recursively expand environment variables in strings, dicts, and lists.

    Supports both ${VAR} and $VAR patterns.
    """
    if isinstance(value, str):
        # Expand ${VAR} pattern
        pattern = re.compile(r'\$\{([^}]+)\}')
        result = pattern.sub(lambda m: os.environ.get(m.group(1), ''), value)
        # Expand $VAR pattern
        pattern = re.compile(r'\$([A-Za-z_][A-Za-z0-9_]*)')
        result = pattern.sub(lambda m: os.environ.get(m.group(1), ''), result)
        return result
    elif isinstance(value, dict):
        return {k: expand_env_vars(v) for k, v in value.items()}
    elif isinstance(value, list):
        return [expand_env_vars(item) for item in value]
    else:
        return value


VALID_LOG_LEVELS = {"debug", "info", "warning", "error"}


@dataclass
class AppConfig:
    """Application-wide configuration."""
    locale: str = "en"
    time_format: str = "locale"
    log_level: str = "info"

    def __post_init__(self):
        self.log_level = self.log_level.lower()
        if self.log_level not in VALID_LOG_LEVELS:
            logger.warning(f"Invalid log_level '{self.log_level}', defaulting to 'info'")
            self.log_level = "info"


@dataclass
class WebConfig:
    """Web server configuration."""
    host: str = "0.0.0.0"
    port: int = 8080
    poll_interval: int = 3000  # ms between status checks on pending page
    pin: str = ""  # empty = no auth required
    session_secret: str = ""  # auto-generated if not set
    base_url: str = ""  # e.g. http://10.0.0.1:8080 — used for links in chat messages
    embed_host: str = ""  # origin the player iframe is loaded from
    ha_token: str = ""  # Home Assistant API token; empty = the /api/ha/ API is off

    # youtube-nocookie keeps www.youtube.com out of the DNS allowlist entirely, but
    # it also drops the signed-in YouTube session that suppresses the bot check.
    # Env-switchable so a bot-check regression can be reverted without a redeploy.
    EMBED_HOSTS = (
        "https://www.youtube-nocookie.com",
        "https://www.youtube.com",
    )

    def __post_init__(self):
        if not self.base_url:
            self.base_url = os.environ.get("BRG_BASE_URL", "")
        if not self.embed_host:
            self.embed_host = os.environ.get("BRG_EMBED_HOST", "")
        if self.embed_host not in self.EMBED_HOSTS:
            self.embed_host = self.EMBED_HOSTS[0]
        self.ha_token = self._load_ha_token()

    HA_TOKEN_MIN_LEN = 32

    def _load_ha_token(self) -> str:
        """Token from the file in BRG_HA_TOKEN_FILE (a Docker secret), else BRG_HA_TOKEN (development)."""
        token = (self.ha_token or "").strip()
        path = os.environ.get("BRG_HA_TOKEN_FILE", "")
        if path:
            try:
                token = Path(path).read_text(encoding="utf-8").strip()
            except OSError as e:
                logger.warning("BRG_HA_TOKEN_FILE could not be read (%s): the Home Assistant API stays off",
                               type(e).__name__)
                return ""
        elif not token:
            token = os.environ.get("BRG_HA_TOKEN", "").strip()
        if token and len(token) < self.HA_TOKEN_MIN_LEN:
            logger.warning("The Home Assistant token is shorter than %d characters: the API stays off",
                           self.HA_TOKEN_MIN_LEN)
            return ""
        return token


@dataclass
class YouTubeConfig:
    """YouTube API configuration."""
    search_max_results: int = 50
    channel_cache_results: int = 200  # max videos per channel in cache
    channel_cache_ttl: int = 1800  # seconds between channel cache refreshes
    ydl_timeout: int = 30  # seconds — max wall-clock time for a single yt-dlp operation
    shorts_enabled: bool = False  # enable Shorts row on homepage


@dataclass
class DatabaseConfig:
    """Database configuration."""
    path: str = "db/videos.db"


@dataclass
class WatchLimitsConfig:
    """Watch time limits configuration."""
    daily_limit_minutes: int = 0
    timezone: str = "America/New_York"
    notify_on_limit: bool = True


@dataclass
class Config:
    """Main configuration container."""
    app: AppConfig = field(default_factory=AppConfig)
    web: WebConfig = field(default_factory=WebConfig)
    youtube: YouTubeConfig = field(default_factory=YouTubeConfig)
    database: DatabaseConfig = field(default_factory=DatabaseConfig)
    watch_limits: WatchLimitsConfig = field(default_factory=WatchLimitsConfig)

    @classmethod
    def from_yaml(cls, path: Path | str) -> "Config":
        """Load configuration from YAML file with environment variable expansion."""
        path = Path(path)
        with open(path, "r") as f:
            raw_config = yaml.safe_load(f)

        # Expand environment variables
        expanded_config = expand_env_vars(raw_config)

        # Construct Config from expanded data
        app_data = expanded_config.get("app", {})
        web_data = expanded_config.get("web", {})
        if expanded_config.get("telegram"):
            logger.warning("config: the telegram section is ignored (Telegram support was removed; the bot uses Signal)")
        youtube_data = expanded_config.get("youtube", {})
        database_data = expanded_config.get("database", {})
        watch_limits_data = expanded_config.get("watch_limits", {})

        return cls(
            app=AppConfig(**app_data),
            web=WebConfig(**web_data),
            youtube=YouTubeConfig(**youtube_data),
            database=DatabaseConfig(**database_data),
            watch_limits=WatchLimitsConfig(**watch_limits_data),
        )

    @classmethod
    def from_env(cls) -> "Config":
        """Load configuration directly from environment variables."""
        return cls(
            app=AppConfig(
                locale=os.environ.get("BRG_LOCALE", "en"),
                time_format=os.environ.get("BRG_TIME_FORMAT", "locale"),
                log_level=os.environ.get("BRG_LOG_LEVEL", "info"),
            ),
            web=WebConfig(
                host=os.environ.get("BRG_WEB_HOST", "0.0.0.0"),
                port=int(os.environ.get("BRG_WEB_PORT", "8080")),
                poll_interval=int(os.environ.get("BRG_POLL_INTERVAL", "3000")),
                pin=os.environ.get("BRG_PIN", ""),
                session_secret=os.environ.get("BRG_SESSION_SECRET", ""),
                base_url=os.environ.get("BRG_BASE_URL", ""),
                embed_host=os.environ.get("BRG_EMBED_HOST", ""),
            ),
            youtube=YouTubeConfig(
                search_max_results=int(os.environ.get("BRG_YOUTUBE_MAX_RESULTS", "50")),
                channel_cache_results=int(os.environ.get("BRG_CHANNEL_CACHE_RESULTS", "200")),
                channel_cache_ttl=int(os.environ.get("BRG_CHANNEL_CACHE_TTL", "1800")),
                ydl_timeout=int(os.environ.get("BRG_YDL_TIMEOUT", "30")),
                shorts_enabled=os.environ.get("BRG_SHORTS_ENABLED", "false").lower() == "true",
            ),
            database=DatabaseConfig(
                path=os.environ.get("BRG_DB_PATH", "db/videos.db"),
            ),
            watch_limits=WatchLimitsConfig(
                daily_limit_minutes=int(os.environ.get("BRG_DAILY_LIMIT_MINUTES", "0")),
                timezone=os.environ.get("BRG_TIMEZONE", "America/New_York"),
                notify_on_limit=os.environ.get("BRG_NOTIFY_ON_LIMIT", "true").lower() == "true",
            ),
        )


def load_config(config_path: str | None = None) -> Config:
    """Load configuration from file or environment.

    Tries in order:
    1. Provided config_path
    2. Default paths: config.yaml, config.yml
    3. Environment variables (fallback)
    """
    config: Config | None = None

    if config_path:
        path = Path(config_path)
        if path.exists():
            config = Config.from_yaml(path)
        else:
            raise FileNotFoundError(f"Config file not found: {config_path}")
    else:
        # Try default paths
        for default_path in ["config.yaml", "config.yml"]:
            path = Path(default_path)
            if path.exists():
                config = Config.from_yaml(path)
                break

    if config is None:
        # Fallback to environment variables
        config = Config.from_env()

    from i18n import normalize_locale, normalize_time_format
    config.app.locale = normalize_locale(config.app.locale)
    config.app.time_format = normalize_time_format(config.app.time_format)

    # Validate timezone at startup
    tz = config.watch_limits.timezone
    if tz:
        try:
            from zoneinfo import ZoneInfo
            ZoneInfo(tz)
        except Exception:
            logger.warning("Invalid timezone %r in config, falling back to UTC", tz)
            config.watch_limits.timezone = ""

    return config
