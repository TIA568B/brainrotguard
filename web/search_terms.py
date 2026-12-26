"""Fixed search terms for the toddler view: an emoji tile and the words it matches. Pure data, no I/O."""

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class SearchTerm:
    id: str                   # url-safe key, lower case: "dog"
    emoji: str                # "🐶"
    label: str                # i18n key shown under the emoji: "Dog"
    words: tuple[str, ...]    # matching words, English and Norwegian
    image: str = ""           # optional picture under /static/search/, shown instead of the emoji


SEARCH_TERMS: tuple[SearchTerm, ...] = (
    SearchTerm("dog", "🐶", "Dog", ("dog", "puppy", "hund", "valp")),
    SearchTerm("baby", "👶", "Baby", ("baby", "babies", "bebis")),
    SearchTerm("cat", "🐱", "Cat", ("cat", "kitten", "katt", "kattunge")),
    SearchTerm("bus", "🚌", "Bus", ("bus", "buss")),
    SearchTerm("car", "🚗", "Car", ("car", "bil")),
    SearchTerm("nature", "🌳", "Nature", ("nature", "forest", "animals", "natur", "skog")),
    SearchTerm("nursery", "🧸", "Nursery", ("nursery", "lullaby", "barnehage", "vuggevise")),
    SearchTerm("school", "🏫", "School", ("school", "skole")),
    SearchTerm("park", "🛝", "Park", ("park", "playground", "lekeplass")),
    SearchTerm("pig", "🐷", "Pig", ("pig", "piglet", "peppa", "gris", "grisen")),
    SearchTerm("bed", "🛏️", "Bed", ("bed", "bedtime", "seng", "leggetid")),
    SearchTerm("doctor", "🩺", "Doctor", ("doctor", "doctors", "nurse", "hospital", "lege", "sykehus")),
    SearchTerm("monkey", "🐵", "Monkey", ("monkey", "ape", "chimp", "apekatt")),
    SearchTerm("dentist", "🦷", "Dentist", ("dentist", "teeth", "toothbrush", "tannlege", "tenner")),
    SearchTerm("potty", "🚽", "Potty", ("potty", "toilet", "potte", "dotrening")),
    SearchTerm("swimming", "🏊", "Swimming", ("swimming", "swim", "pool", "svømming", "svømme", "basseng")),
    SearchTerm("splash", "💦", "Splash", ("splash", "puddle", "puddles", "plask", "sølepytt")),
    SearchTerm("vegan", "🥦", "Vegan", ("vegan", "plant-based", "veggie", "veggies", "vegansk")),
    SearchTerm("sandpit", "🪣", "Sandpit", ("sandpit", "sandbox", "sand pit", "sandkasse"),
               image="/static/search/sandpit.png"),
    SearchTerm("beach", "🏖️", "Beach", ("beach", "seaside", "strand", "stranden")),
    SearchTerm("bath", "🛁", "Bath", ("bath", "bathtime", "bath time", "bad", "badetid")),
    SearchTerm("horse", "🐴", "Horse", ("horse", "pony", "ponies", "hest", "hester", "ponni")),
    # There is no sea horse emoji: the tile shows a picture, with a fish as the fallback.
    SearchTerm("seahorse", "🐠", "Sea horse", ("seahorse", "sea horse", "sjøhest", "sjøhester"),
               image="/static/search/seahorse.png"),
)

_ID_RE = re.compile(r"[a-z0-9-]+")
_BY_ID = {t.id: t for t in SEARCH_TERMS}
if len(_BY_ID) != len(SEARCH_TERMS) or not all(_ID_RE.fullmatch(i) for i in _BY_ID):
    raise ValueError("SEARCH_TERMS ids must be unique and match [a-z0-9-]+")

# One regex per term: whole word, optional s/es suffix. Words are escaped; no user text enters it.
_PATTERNS = {
    t.id: re.compile(r"(?<!\w)(?:" + "|".join(re.escape(w) for w in t.words) + r")(?:e?s)?(?!\w)", re.IGNORECASE)
    for t in SEARCH_TERMS
}


def term_by_id(term_id: str) -> SearchTerm | None:
    return _BY_ID.get(term_id)


def matches(term: SearchTerm, video: dict) -> bool:
    """True when the video's title or channel name holds one of the term's words as a whole word."""
    pattern = _PATTERNS[term.id]
    return any(pattern.search(video.get(k) or "") for k in ("title", "channel_name"))
