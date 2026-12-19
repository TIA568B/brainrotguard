"""Parent gate for toddler profiles: a maths problem plus a language problem.

Problems are generated here. The answer lives only in this process (a dict keyed by a random
challenge id); the session cookie holds the id and progress, never the answer, and the HTML
never marks the right option. Wrong answers are rate limited per profile.

shortcut: state is in process memory (single uvicorn worker). Use a DB table if you run several workers.
"""

import hmac
import os
import random
import secrets
import threading
import time

MAX_LEVEL = 5
GATE_OPEN_SECONDS = 600
CHALLENGE_TTL = 300
MAX_FAILS = 5
FAIL_WINDOW = 300

_rng = random.SystemRandom()
_lock = threading.Lock()
_challenges: dict[str, dict] = {}
_fails: dict[str, list[float]] = {}

# level -> (max addend, number of choices)
_MATH = {1: (5, 4), 2: (9, 6), 3: (10, 6), 4: (15, 6), 5: (5, 6)}

WORDS = [
    ("CAT", "\U0001f431"), ("DOG", "\U0001f436"), ("SUN", "\u2600\ufe0f"), ("CAR", "\U0001f697"),
    ("FISH", "\U0001f41f"), ("BEE", "\U0001f41d"), ("COW", "\U0001f42e"), ("PIG", "\U0001f437"),
    ("HAT", "\U0001f3a9"), ("BUS", "\U0001f68c"), ("EGG", "\U0001f95a"), ("STAR", "\u2b50"),
    ("FROG", "\U0001f438"), ("DUCK", "\U0001f986"), ("CAKE", "\U0001f382"), ("BALL", "\u26bd"),
]
LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def effective_level(profile_level) -> int:
    """Profile level, raised to the BRG_GATE_LEVEL env floor when set. Clamped to 1..MAX_LEVEL."""
    try:
        floor = int(os.environ.get("BRG_GATE_LEVEL", "") or 0)
    except ValueError:
        floor = 0
    try:
        lvl = int(profile_level or 1)
    except (TypeError, ValueError):
        lvl = 1
    return max(1, min(MAX_LEVEL, max(lvl, floor)))


def make_math(level: int) -> dict:
    top, n_choices = _MATH[level]
    if level == 3:      # subtraction, never negative
        a = _rng.randint(3, top)
        b = _rng.randint(1, a - 1)
        op, answer = "-", a - b
    elif level == 5:    # small times table
        a, b = _rng.randint(2, top), _rng.randint(2, top)
        op, answer = "\u00d7", a * b
    elif level == 4:
        a, b = _rng.randint(5, top), _rng.randint(2, 9)
        op, answer = "+", a + b
    else:
        a, b = _rng.randint(1, top), _rng.randint(1, top)
        op, answer = "+", a + b
    options = {answer}
    while len(options) < n_choices:
        cand = answer + _rng.choice([-4, -3, -2, -1, 1, 2, 3, 4])
        if cand >= 0:
            options.add(cand)
    options = [str(o) for o in options]
    _rng.shuffle(options)
    return {"kind": "math", "a": a, "b": b, "op": op, "answer": str(answer), "options": options}


def make_lang(level: int) -> dict:
    word, emoji = _rng.choice(WORDS)
    if level <= 2:      # see a word, pick its picture
        n = 3 if level == 1 else 4
        others = _rng.sample([e for w, e in WORDS if w != word], n - 1)
        options = others + [emoji]
        _rng.shuffle(options)
        return {"kind": "word_to_picture", "word": word, "answer": emoji, "options": options}
    n = 4 if level == 3 else 6   # see a picture, pick its first letter
    others = _rng.sample([c for c in LETTERS if c != word[0]], n - 1)
    options = others + [word[0]]
    _rng.shuffle(options)
    return {"kind": "picture_to_letter", "emoji": emoji, "answer": word[0], "options": options}


def new_challenge(profile_id: str, step: str, level: int, replace_id: str = "") -> tuple[str, dict]:
    """Create a challenge for step 'math' or 'lang'. Returns (challenge_id, public_view without the answer)."""
    data = make_math(level) if step == "math" else make_lang(level)
    cid = secrets.token_urlsafe(16)
    now = time.time()
    with _lock:
        _challenges.pop(replace_id, None)
        for k in [k for k, v in _challenges.items() if v["exp"] < now]:
            del _challenges[k]
        if len(_challenges) > 2000:      # bound memory under abuse
            _challenges.clear()
        _challenges[cid] = {"answer": data["answer"], "profile": profile_id, "step": step, "exp": now + CHALLENGE_TTL}
    return cid, {k: v for k, v in data.items() if k != "answer"}


def check_answer(cid: str, profile_id: str, step: str, choice: str) -> bool:
    """Single use: the challenge is consumed whatever the result."""
    with _lock:
        rec = _challenges.pop(cid, None)
    if not rec or rec["exp"] < time.time() or rec["profile"] != profile_id or rec["step"] != step:
        return False
    return hmac.compare_digest(rec["answer"].encode(), (choice or "").encode())


def is_locked_out(profile_id: str) -> int:
    """Seconds left of the lockout, or 0 when attempts are allowed."""
    now = time.time()
    with _lock:
        recent = [t for t in _fails.get(profile_id, []) if now - t < FAIL_WINDOW]
        _fails[profile_id] = recent
        if len(recent) >= MAX_FAILS:
            return int(FAIL_WINDOW - (now - recent[0])) + 1
    return 0


def record_failure(profile_id: str) -> None:
    with _lock:
        _fails.setdefault(profile_id, []).append(time.time())


def reset_state() -> None:
    """For tests."""
    with _lock:
        _challenges.clear()
        _fails.clear()


def gate_is_open(session) -> bool:
    return float(session.get("gate_until") or 0) > time.time()


def open_gate(session) -> None:
    session["gate_until"] = time.time() + GATE_OPEN_SECONDS
    for k in ("gate_step", "gate_cid"):
        session.pop(k, None)


def close_gate(session) -> None:
    for k in ("gate_until", "gate_step", "gate_cid"):
        session.pop(k, None)


def is_toddler_locked(session, profile) -> bool:
    """True when the profile is in toddler mode and the parent gate has not been passed."""
    return bool(profile and profile.get("toddler_mode")) and not gate_is_open(session)
