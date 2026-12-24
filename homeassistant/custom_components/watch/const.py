"""Constants for the Watch integration."""

from datetime import timedelta

DOMAIN = "watch"

CONF_URL = "url"
CONF_TOKEN = "token"
CONF_VERIFY_SSL = "verify_ssl"

POLL_PLAYING = timedelta(seconds=10)
POLL_IDLE = timedelta(seconds=60)
REFRESH_AFTER_COMMAND_SEC = 2
REQUEST_TIMEOUT_SEC = 15

DEFAULT_KILL_MINUTES = 30
CARD_URL = "/watch/watch-card.js"
