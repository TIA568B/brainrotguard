"""The bot's light markdown, rendered as Signal text with styles.

Handlers write messages with **bold**, _italic_, `code`, ~~strike~~ and [label](url); a backslash
makes the next character literal. Signal has no markup: render() returns the plain text and the
style ranges signal-cli takes ("start:length:STYLE", counted in UTF-16 code units).

Single * is never markup, and _ only counts at word edges, so video titles such as "5*" or
"snake_case_song" come through unchanged.
"""

import re

_ITALIC_OPEN = re.compile(r"(?<![\w\\])_(?=\S)")


def _u16(s: str) -> int:
    return len(s.encode("utf-16-le")) // 2


def _find_close(text: str, mark: str, start: int, word_edge: bool = False) -> int:
    """Index of the closing mark from start, skipping backslash escapes; -1 if none on this line."""
    i = start
    while i < len(text):
        c = text[i]
        if c == "\\":
            i += 2
            continue
        if c == "\n" and mark in ("_", "`"):
            return -1
        if text.startswith(mark, i) and i > start and not text[i - 1].isspace():
            if not word_edge or i + len(mark) >= len(text) or not (text[i + len(mark)].isalnum() or text[i + len(mark)] == "_"):
                return i
        i += 1
    return -1


def render(text: str) -> tuple[str, list[str]]:
    """(plain text, styles) for a markdown string."""
    out: list[str] = []
    styles: list[str] = []
    pos = 0          # UTF-16 length of what is in out

    def emit(s: str) -> None:
        nonlocal pos
        out.append(s)
        pos += _u16(s)

    def styled(inner: str, style: str, literal: bool = False) -> None:
        nonlocal pos
        if literal:
            body, inner_styles = re.sub(r"\\(.)", r"\1", inner), []
        else:
            body, inner_styles = render(inner)
        start = pos
        for st in inner_styles:
            s, ln, name = st.split(":")
            styles.append(f"{int(s) + start}:{ln}:{name}")
        emit(body)
        if pos > start:
            styles.append(f"{start}:{pos - start}:{style}")

    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c == "\\" and i + 1 < n:
            emit(text[i + 1])
            i += 2
            continue
        if text.startswith("```", i):
            j = text.find("```", i + 3)
            if j != -1:
                styled(text[i + 3:j].strip("\n"), "MONOSPACE", literal=True)
                i = j + 3
                continue
        for mark, style in (("**", "BOLD"), ("~~", "STRIKETHROUGH")):
            if text.startswith(mark, i):
                j = _find_close(text, mark, i + 2)
                if j != -1:
                    styled(text[i + 2:j], style)
                    i = j + 2
                    break
        else:
            if c == "`":
                j = text.find("`", i + 1)
                if j != -1 and "\n" not in text[i + 1:j]:
                    styled(text[i + 1:j], "MONOSPACE", literal=True)
                    i = j + 1
                    continue
            if c == "_" and _ITALIC_OPEN.match(text, i):
                j = _find_close(text, "_", i + 1, word_edge=True)
                if j != -1:
                    styled(text[i + 1:j], "ITALIC")
                    i = j + 1
                    continue
            if c == "[":
                m = re.compile(r"\[((?:\\.|[^\]\\])*)\]\(((?:\\.|[^)\\\s])+)\)").match(text, i)
                if m:
                    label, _ = render(m.group(1))
                    url = re.sub(r"\\(.)", r"\1", m.group(2))
                    emit(url if label.strip() in ("", url) else f"{label}: {url}")
                    i = m.end()
                    continue
            emit(c)
            i += 1
            continue
        continue
    return "".join(out), styles


def plain(text: str) -> str:
    return render(text)[0]


def clip(text: str, styles: list[str], limit: int) -> tuple[str, list[str]]:
    """Cut text to limit characters and drop the styles that no longer fit."""
    if len(text) <= limit:
        return text, styles
    text = text[:limit]
    size = _u16(text)
    kept = []
    for st in styles:
        s, ln, name = st.split(":")
        s, ln = int(s), int(ln)
        if s < size:
            kept.append(f"{s}:{min(ln, size - s)}:{name}")
    return text, kept
