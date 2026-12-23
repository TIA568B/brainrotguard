"""Constants for the KidSafe Watch integration."""

from datetime import timedelta

DOMAIN = "kidsafe"

CONF_URL = "url"
CONF_TOKEN = "token"
CONF_VERIFY_SSL = "verify_ssl"

POLL_PLAYING = timedelta(seconds=10)
POLL_IDLE = timedelta(seconds=60)
REFRESH_AFTER_COMMAND_SEC = 2
REQUEST_TIMEOUT_SEC = 15

DEFAULT_KILL_MINUTES = 30
CARD_URL = "/kidsafe/kidsafe-card.js"
