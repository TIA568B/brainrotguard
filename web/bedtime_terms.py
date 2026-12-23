"""Words that mark a video as a bedtime video. Pure data and one matcher, no I/O.

How the list was chosen: candidate words were counted over the titles of the approved catalogue
(the catalogue stores no descriptions, so titles are all there is). Words that hit real bedtime videos
stayed; words that hit unrelated videos ("night" in Bonfire Night, "calm", "moon", "twinkle") were dropped.
Norwegian and a few common phrases are included so new channels work without a code change.
"""

import re

BEDTIME_WORDS: tuple[str, ...] = (
    "bed", "bedtime", "bed time", "bedtimes", "sleepy", "sleepy time", "sleep", "sleeping", "asleep",
    "goodnight", "good night", "night night", "lullaby", "lullabies", "nap", "naptime", "nap time",
    "sweet dreams", "dreamland",
    "vuggevise", "vuggeviser", "sovesang", "sov", "sove", "sover", "natta", "god natt", "leggetid", "sengetid",
)

# Whole word or phrase, case-insensitive, optional s/es suffix (same style as web/search_terms.py).
_PATTERN = re.compile(
    r"(?<!\w)(?:" + "|".join(re.escape(w).replace(r"\ ", r"\s+") for w in BEDTIME_WORDS) + r")(?:e?s)?(?!\w)",
    re.IGNORECASE,
)


def is_bedtime_video(video: dict) -> bool:
    """True when the title or description holds a bedtime word."""
    return any(_PATTERN.search(video.get(k) or "") for k in ("title", "description"))
