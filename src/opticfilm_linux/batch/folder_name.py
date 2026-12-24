"""A folder name proposed from what the owner typed about a collection.

The owner's convention: the date first, then the topics joined by ``+``, the words of a topic
joined by ``-``, all lower case: "Summer 1974, Lake Como, Anna and Peter" becomes
``summer-74-lake-como+anna+peter``.

- Date: ``mon-YY`` when one month and one year were typed, ``season-YY`` for a season and a
  year, the full year when only a year was typed, ``YY-YY`` for two or more years (first and
  last typed). A month or season without a year stands alone. Nothing is guessed: no date typed
  means no date prefix, and a bare two-digit number is not a year (only ``'74`` is).
- Topics: split at commas, semicolons, new lines, "and", "or" and "&". Date words are taken out;
  a preposition left dangling at either end of a topic ("Bergen in") is dropped.
- Only letters and digits survive inside a word, so no separator, dot or control character can
  reach the folder name. Letters outside ASCII are kept.

Pure and deterministic, never raises; the result is only a proposal for an editable field.
"""

from __future__ import annotations

import re
import unicodedata

MAX_FOLDER = 64
MAX_BYTES = 200

MONTHS = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3, "apr": 4,
    "april": 4, "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7, "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9, "oct": 10, "october": 10, "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}  # fmt: skip
MONTH_LABELS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
SEASONS = {
    "spring": "spring",
    "summer": "summer",
    "fall": "fall",
    "autumn": "fall",
    "winter": "winter",
}
_DANGLING = frozenset("in at on of from during around circa ca and or the".split())
_TOPIC_BREAK = re.compile(r"[,;\n\r&]|\band\b|\bor\b", re.IGNORECASE)
_YEAR = re.compile(r"^(?:(19|20)(\d\d)|['’](\d\d))$")


def _words(topic: str) -> list[str]:
    cleaned = []
    for raw in topic.split():
        word = "".join(ch for ch in unicodedata.normalize("NFC", raw) if ch.isalnum() or ch in "'’")
        if word:
            cleaned.append(word)
    return cleaned


def _year(word: str) -> int | None:
    match = _YEAR.match(word)
    if match is None:
        return None
    if match.group(3) is not None:
        return 1900 + int(match.group(3))  # '74: the owner's slides are from the last century
    return int(match.group(1) + match.group(2))


def _plain(word: str) -> str:
    return "".join(ch for ch in word.lower() if ch.isalnum())


def _strip_dangling(words: list[str]) -> list[str]:
    while words and words[0] in _DANGLING:
        words = words[1:]
    while words and words[-1] in _DANGLING:
        words = words[:-1]
    return words


def _prefix(years: list[int], months: list[int], seasons: list[str]) -> str:
    distinct_years = sorted(set(years))
    distinct_months = sorted(set(months))
    short = [f"{y % 100:02d}" for y in distinct_years]
    if len(distinct_years) > 1:
        return f"{short[0]}-{short[-1]}"
    when = ""
    if len(distinct_months) == 1:
        when = MONTH_LABELS[distinct_months[0] - 1]
    elif not distinct_months and len(set(seasons)) == 1:
        when = seasons[0]
    if distinct_years:
        return f"{when}-{short[0]}" if when else str(distinct_years[0])
    return when


def _fits(name: str) -> bool:
    return len(name) <= MAX_FOLDER and len(name.encode("utf-8")) <= MAX_BYTES


def _cap(name: str) -> str:
    if _fits(name):
        return name
    head = name[:MAX_FOLDER]
    while not _fits(head):
        head = head[:-1]
    cut = max(head.rfind("+"), head.rfind("-"))
    return (head[:cut] if cut > 0 else head).rstrip("+-")


def folder_name(text: str) -> str:
    """The proposed folder name for ``text``, or "" when nothing usable was typed."""
    if not isinstance(text, str):
        return ""
    years: list[int] = []
    months: list[int] = []
    seasons: list[str] = []
    topics: list[list[str]] = []
    for part in _TOPIC_BREAK.split(text):
        kept: list[str] = []
        for word in _words(part):
            year = _year(word)
            lower = _plain(word)
            if year is not None:
                years.append(year)
            elif lower in MONTHS:
                months.append(MONTHS[lower])
                kept.append(lower)  # put back below if it does not go in the prefix
            elif lower in SEASONS:
                seasons.append(SEASONS[lower])
            elif lower:
                kept.append(lower)
        topics.append(kept)
    month_in_prefix = len(set(months)) == 1 and len(set(years)) <= 1
    if month_in_prefix:
        topics = [[w for w in t if w not in MONTHS] for t in topics]
    names = ["-".join(words) for t in topics if (words := _strip_dangling(t))]
    prefix = _prefix(years, months if month_in_prefix else [], seasons)
    body = "+".join(names)
    name = f"{prefix}-{body}" if prefix and body else prefix or body
    return _cap(name.lstrip("."))
