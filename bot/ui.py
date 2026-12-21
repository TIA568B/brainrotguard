"""The small message model the command handlers build, and the Signal backend renders.

On Signal, buttons become a poll (2 to 10 choices) or numbered reply codes (see bot/signal_bot.py).
"""

from dataclasses import dataclass, field
from typing import Any, Optional

# Handlers receive an update (effective_message, effective_chat, effective_user, callback_query)
# and a context (args, bot). Both are plain namespaces built by the Signal backend.
Update = Any
Context = Any

# parse_mode value meaning "the text uses the bot's light markdown" (see bot/helpers.py _md).
MARKDOWN = "markdown"


@dataclass
class Button:
    text: str
    callback_data: Optional[str] = None
    url: Optional[str] = None


@dataclass
class Keyboard:
    inline_keyboard: list[list[Button]] = field(default_factory=list)
    question: str = ""      # the poll question on Signal (default: the message's first line)


@dataclass
class ForceReply:
    """Marks a prompt that waits for a typed answer. Signal needs nothing extra for it."""
    selective: bool = True
