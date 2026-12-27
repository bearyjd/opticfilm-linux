"""A folder name proposed from what the owner typed about a collection.

The owner's convention: the date first, then the topics joined by ``+``, the words of a topic
joined by ``-``, all lower case: "Summer 1974, Lake Como, Anna and Peter" becomes
``summer-74-lake-como+anna+peter``, and a name already written that way comes back unchanged.

- Date: read once, by ``guess.read_text``, the same reading that fills the form's date, so the
  folder and the saved date always agree. ``mon-YY`` for a year and month, ``season-YY`` for a
  season said directly before the year, ``YY-YY`` for a range of years, the full year for a
  year alone; four digits where two could be 19YY or 20YY. What the date stands for is taken
  out of the words once; everything else, other years included, stays. No date saved means no
  prefix, and then every word stays as typed.
- A name already in the convention ("summer-1974-harbor-1974+ann+bob") is kept byte for byte,
  however long: the form refuses one over its limits and says why.
- Any other name longer than the form takes is cut at a separator, and ``cut`` says so.
- Topics: split at commas, semicolons, colons, line breaks, "+", "&", "and", "or", and a slash
  between words. A preposition left dangling at either end of a topic ("Bergen in") is dropped.
- Words: any character that is not a letter, digit or combining mark separates words
  ("Smith-Jones", "St.Moritz"), so no separator, dot or control character reaches the name; an
  apostrophe is dropped ("Grandma's" is ``grandmas``). Letters outside ASCII are kept.

Pure and deterministic, never raises; the result is only a proposal for an editable field.
"""

from __future__ import annotations

import datetime
import re
import unicodedata
from dataclasses import dataclass

from opticfilm_linux.batch.guess import Reading, read_text
from opticfilm_linux.batch.metadata import LATEST_YEAR_BACK, EstimatedDate

MAX_FOLDER = 120  # the form's own limits (quick_batch takes them from here)
MAX_BYTES = 200

MONTH_LABELS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_SEASON_LABELS = {"autumn": "fall"}
_DANGLING = frozenset("in at on of from during around circa ca and or the".split())
_TOPIC_BREAK = re.compile(r"[,;:+&\n\r]|(?<!\d)/|/(?!\d)|\band\b|\bor\b", re.IGNORECASE)
_APOSTROPHES = "'’"


@dataclass(frozen=True)
class FolderReading:
    name: str  # the proposed folder name, "" when nothing usable was typed
    date: EstimatedDate | None  # the date the form saves, from the same reading
    cut: bool = False  # words were left out to fit the limits: the form says so


def _words(topic: str) -> list[str]:
    words, current = [], []
    for ch in topic:
        if ch in _APOSTROPHES:
            continue
        if unicodedata.category(ch)[0] in "LNM":
            current.append(ch)
        elif current:
            words.append("".join(current).lower())
            current = []
    if current:
        words.append("".join(current).lower())
    return words


def _strip_dangling(words: list[str]) -> list[str]:
    while words and words[0] in _DANGLING:
        words = words[1:]
    while words and words[-1] in _DANGLING:
        words = words[:-1]
    return words


def _two_digits(year: int, hi: int) -> str:
    """``72`` when it can only be read back as 1972, else the full year (``2005``)."""
    return f"{year % 100:02d}" if year < 2000 and 2000 + year % 100 > hi else str(year)


def _prefix(reading: Reading, hi: int) -> str:
    date = reading.guess.date
    if date is None:
        return ""
    if reading.years is not None:
        first, last = reading.years
        return f"{first % 100:02d}-{last % 100:02d}"
    if date.month is not None:
        return f"{MONTH_LABELS[date.month - 1]}-{_two_digits(date.year, hi)}"
    if reading.season:
        season = _SEASON_LABELS.get(reading.season, reading.season)
        return f"{season}-{_two_digits(date.year, hi)}"
    return str(date.year)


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


_GUESSED = object()  # read_folder's date: the one the text gives


def _corrected(reading: Reading, date: EstimatedDate | None, hi: int) -> tuple[str, str]:
    """The prefix and the words for a date the owner set instead of the one the text gives: the
    first place the text says that year (with its month, when one is saved) is taken out, and
    every other word and number stays, the year the text gave included."""
    if date is None:
        return "", reading.scanned
    month = rf"\b{MONTH_LABELS[date.month - 1]}[a-z]*\.?\s+" if date.month else ""
    said = re.compile(rf"(?:{month})?\b{date.year}\b" if month else rf"\b{date.year}\b", re.I)
    prefix = f"{MONTH_LABELS[date.month - 1]}-{_two_digits(date.year, hi)}" if date.month else ""
    return prefix or str(date.year), said.sub(" ", reading.scanned, count=1)


def read_folder(text: str, *, this_year: int | None = None, date=_GUESSED) -> FolderReading:
    """The proposed folder name for ``text`` and the date the form saves, from one reading.
    ``date`` is the date the form will save when the owner changed it (None: no date)."""
    year = this_year if this_year is not None else datetime.date.today().year
    reading = read_text(text if isinstance(text, str) else "", this_year=year)
    if reading.kept:  # the owner's own name: as typed; the form refuses one it cannot take
        return FolderReading(reading.scanned, reading.guess.date)
    if date is _GUESSED or date == reading.guess.date:
        date = reading.guess.date
        prefix, rest = _prefix(reading, year - LATEST_YEAR_BACK), reading.rest
    else:
        prefix, rest = _corrected(reading, date, year - LATEST_YEAR_BACK)
    plain = unicodedata.normalize("NFKC", rest)  # "ﬁ" is fi, "①" is 1
    topics = (_strip_dangling(_words(part)) for part in _TOPIC_BREAK.split(plain))
    body = "+".join("-".join(words) for words in topics if words)
    whole = unicodedata.normalize("NFC", f"{prefix}-{body}" if prefix and body else prefix or body)
    name = _cap(whole.lstrip("."))
    return FolderReading(_unambiguous(name, date, year), date, cut=name != whole.lstrip("."))


def _unambiguous(name: str, date: EstimatedDate | None, year: int) -> str:
    """A name built from words that happens to start like a convention date ("may-72-harbor"
    from "may 72, harbor", which saved no date) is joined with "+" there, so it never reads back
    as a date the form does not save. Every word stays."""
    again = read_text(name, this_year=year)
    if again.kept and again.guess.date is not None and again.guess.date != date:
        return name.replace("-", "+", 1)
    return name


def folder_name(text: str, *, this_year: int | None = None) -> str:
    """The proposed folder name for ``text``, or "" when nothing usable was typed."""
    return read_folder(text, this_year=this_year).name
