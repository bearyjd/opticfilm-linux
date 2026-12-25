"""A deterministic, English-only proposal of a batch description and estimated date.

The owner types whatever they know ("Maine trip, summer 1974, Kodachrome"). ``guess_batch``
proposes the description (their words) and a date for the existing fields. The date is always
an ``EstimatedDate`` (a year or a year and month); what cannot be said in one is offered as
``alternatives`` the owner can pick, with ``notes`` saying why. No network, no AI, never raises.

The rules are few on purpose: the saved date is shown beside the folder name, so a wrong guess
is seen and fixed there, not guessed around with word lists.

- A name already in the owner's convention (``oct-72-harbor+ann``) is read from its date part.
- One plausible year is the year, whatever word is beside it ("Lake house 1972").
- A month or season counts only directly before the year, with or without a comma ("July,
  1972", "summer 1974"). With another month word about, or a month that may be a first name
  followed by a comma ("Aunt May, 1972"), only the year is saved.
- Two years make a range only when joined by "-" or "/" ("1972-73"); otherwise the first date
  said is the date and the other years are offered.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field

from opticfilm_linux.batch.metadata import (
    EARLIEST_YEAR,
    LATEST_YEAR_BACK,
    MAX_DESCRIPTION,
    EstimatedDate,
)

MAX_RANGE_YEARS = 15
MAX_CONFLICT_YEARS = 5
MAX_SCAN_CHARS = 5000

Pick = tuple[int, int | None]
Span = tuple[int, int]

_MONTH_NAMES = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
_SEASONS = {
    "spring": (3, 4, 5),
    "summer": (6, 7, 8),
    "fall": (9, 10, 11),
    "autumn": (9, 10, 11),
    "winter": (12, 1, 2),
}
_DECADE_WORDS = {
    "twenties": 20,
    "thirties": 30,
    "forties": 40,
    "fifties": 50,
    "sixties": 60,
    "seventies": 70,
    "eighties": 80,
    "nineties": 90,
}
# Months that are also first names: followed by a comma ("Aunt May, 1972") they may be a name
_NAME_MONTHS = ("jan", "april", "may", "june", "august")
_F = re.IGNORECASE | re.ASCII
_QUOTE = "['’]"
_DASH = "[-–—]"
_SEP = r"[\s,./–—-]{0,3}(?:of\s+)?"
_MONTHS = (
    r"jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|"
    r"sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?"
)
_SEASON_WORDS = "spring|summer|fall|autumn|winter"


def _mon(name: str) -> str:
    return rf"(?<![A-Za-z])(?P<{name}>{_MONTHS})(?![A-Za-z])\.?"


_YEAR4 = r"[12]\d{3}"
_RE_DECADE4 = re.compile(rf"(?<!\d)(?P<d>[12]\d\d0){_QUOTE}?s(?![A-Za-z\d])", _F)
_RE_DECADE2 = re.compile(rf"(?<![\w'’]){_QUOTE}?(?P<d>\d0){_QUOTE}?s(?![A-Za-z\d])", _F)
_RE_DECADE_WORD = re.compile(rf"\b(?P<d>{'|'.join(_DECADE_WORDS)})\b", _F)
_RE_ISO = re.compile(r"(?<![\d-])(?P<y>\d{4})-(?P<m>\d{1,2})-(?P<d>\d{1,2})(?![\d-])", _F)
_RE_SLASH3 = re.compile(
    r"(?<![\d/.])(?P<a>\d{1,2})(?P<s>[/.])(?P<b>\d{1,2})(?P=s)(?P<y>\d{4})(?![\d/.]\d)", _F
)
_RE_MON_DAY_YEAR = re.compile(
    rf"{_mon('m')}\s*(?P<d>\d{{1,2}})(?:st|nd|rd|th)?\s*,?\s*(?P<y>\d{{4}})(?!\d)", _F
)
_RE_DAY_MON_YEAR = re.compile(
    rf"(?<!\d)(?P<d>\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?{_mon('m')}\s*,?\s*(?P<y>\d{{4}})(?!\d)",
    _F,
)
_DAY_ORD = r"(?:st|nd|rd|th)?"
_DAYS = rf"(?P<d1>\d{{1,2}}){_DAY_ORD}\s*(?:{_DASH}|\bto\b)\s*(?P<d2>\d{{1,2}}){_DAY_ORD}"
_RE_MON_DAY_RANGE = re.compile(rf"{_mon('m')}\s*{_DAYS}\s*,?\s*(?P<y>\d{{4}})(?!\d)", _F)
_RE_DAY_RANGE_MON = re.compile(
    rf"(?<!\d){_DAYS}\s+(?:of\s+)?{_mon('m')}\s*,?\s*(?P<y>\d{{4}})(?!\d)", _F
)
# Two years are a range only when joined by a dash or a slash
_RE_MON_YEAR_RANGE = re.compile(
    rf"{_mon('a')}{_SEP}(?P<ya>\d{{4}})\s*{_DASH}\s*{_mon('b')}{_SEP}(?P<yb>\d{{4}})(?!\d)", _F
)
_RE_MON_RANGE = re.compile(
    rf"{_mon('a')}\s*(?:{_DASH}|\bto\b|through|thru)\s*{_mon('b')}{_SEP}(?P<y>\d{{4}})(?!\d)", _F
)
_RE_YEAR_RANGE = re.compile(
    rf"(?<![\d/])(?P<a>{_YEAR4})\s*[-–—/]\s*(?P<b>{_YEAR4}|\d{{2}})(?![\d/])", _F
)
_RE_SHORT_RANGE = re.compile(
    rf"(?<![\w'’./:-]){_QUOTE}(?P<a>\d{{2}})\s*{_DASH}\s*{_QUOTE}?(?P<b>\d{{2}})(?![\w/:-])(?!\.\d)",
    _F,
)
# A month directly before the year, with or without a comma: "July 1972", "July, 1972"
_RE_MON_YEAR = re.compile(rf"{_mon('m')}(?P<sep>{_SEP})(?P<y>\d{{4}})(?!\d)", _F)
# A month with a two-digit year: "Oct '72", "Oct-72", "October 72"; after a space only a number
# that cannot be a day ("June 30" is a day)
_RE_MON_SHORT_YEAR = re.compile(
    rf"{_mon('m')}(?:\s*{_QUOTE}|[-–—.]|\s+(?=[4-9]\d|3[2-9]))(?P<y>\d{{2}})(?![\d])", _F
)
# A season directly before the year: "summer 1974", "Summer, 1974", "winter of '79", "fall 68"
_RE_SEASON_YEAR = re.compile(
    rf"\b(?P<s>{_SEASON_WORDS})\b(?:\s+of)?[\s,–—-]{{1,3}}"
    rf"(?:(?P<y>{_YEAR4})|{_QUOTE}?(?P<yy>\d{{2}}))(?![\w'’])",
    _F,
)
_RE_SEASON = re.compile(rf"\b(?P<s>{_SEASON_WORDS})\b", _F)
_RE_GAP = re.compile(r"[\s,]*(?:of\s+)?", _F)
_RE_MONTH_WORD = re.compile(_mon("m"), _F)
_RE_NUM_YM = re.compile(r"(?<![\d/])(?P<y>\d{4})[-/](?P<m>\d{1,2})(?![\d/-])", _F)
_RE_NUM_MY = re.compile(r"(?<![\d/.-])(?P<m>\d{1,2})/(?P<y>\d{4})(?![\d/])", _F)
_RE_SHORT_YEAR = re.compile(rf"(?<![\w'’]){_QUOTE}(?P<y>\d{{2}})(?!\d)", _F)
_RE_APPROX = re.compile(
    r"(?:(?<![A-Za-z])(?:circa|ca|(?-i:c)|about|approx(?:imately)?|around)\b\.?\s*|~\s*)"
    rf"(?P<y>{_YEAR4})(?![A-Za-z\d])|(?<![A-Za-z\d])(?P<y2>{_YEAR4})ish\b",
    _F,
)
# a year stands alone: not glued to letters or digits, not "v1.1974", not after "555-"
_RE_YEAR = re.compile(
    rf"(?<![A-Za-z\d])(?<![A-Za-z\d]\.)(?<!\b\d{{3}}-)(?P<y>{_YEAR4})(?![A-Za-z\d])", _F
)
# The owner's folder convention: lower case, no spaces, words joined by "-" and "+", with a
# date part first: "oct-72-harbor+ann", "summer-1974-harbor", "72-74-harbor", "1972-harbor"
_RE_CONVENTION_SHAPE = re.compile(r"[^\W_]+(?:[-+][^\W_]+)*")
_RE_CONVENTION_DATE = re.compile(
    rf"(?:(?P<m>{_MONTHS})|(?P<s>{_SEASON_WORDS}))-(?P<y>\d{{4}}|\d{{2}})"
    r"|(?P<a>\d{2})-(?P<b>\d{2})|(?P<y4>\d{4})",
    re.ASCII,
)


@dataclass(frozen=True)
class BatchGuess:
    """``date`` is the default pick (None when nothing can be said); ``alternatives`` are the
    other picks the owner may choose, in order; ``notes`` say in plain words what was done."""

    description: str
    date: EstimatedDate | None
    alternatives: tuple[EstimatedDate, ...] = ()
    notes: tuple[str, ...] = ()


@dataclass
class _Item:
    """A date said in the text: where it was said, and the part that is only its year."""

    kind: (
        str  # "single", "months" (a month range in one year), "range", "span" (months across years)
    )
    full: tuple[Span, ...]
    year_only: tuple[Span, ...]  # what a year-only date stands for: month and season words stay
    year: int
    last: int = 0  # the last year of a range or span
    month: int | None = None
    season: str = ""
    months: tuple[int, ...] = ()
    picks: tuple[Pick, ...] = ()
    name_month: str = ""  # "May" in "Aunt May, 1972": perhaps a first name, not a month

    @property
    def start(self) -> int:
        return min(start for start, _ in self.full)

    def years(self) -> tuple[int, ...]:
        return (self.year, self.last) if self.kind in ("range", "span") else (self.year,)


@dataclass
class _Found:
    items: list[_Item] = field(default_factory=list)
    decades: list[int] = field(default_factory=list)
    loose_seasons: list[str] = field(default_factory=list)  # not next to a year: words, not dates
    months_left: set[int] = field(default_factory=set)  # month words not next to a year
    notes: list[str] = field(default_factory=list)


@dataclass
class _Decision:
    default: Pick | None = None
    picks: list[Pick] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    used: list[Span] = field(default_factory=list)  # what the date stands for in the text
    years: tuple[int, int] | None = None  # the range of years the date was read from
    season: str = ""  # the one season said next to the year, when no month is saved


def _blank(pattern: re.Pattern[str], text: str, handler: Callable[[re.Match[str]], bool]) -> str:
    """Blank each match the handler consumed (same length, so positions hold); keep the rest."""
    return pattern.sub(lambda m: " " * len(m.group(0)) if handler(m) else m.group(0), text)


def _add(found: _Found, kind: str, m: re.Match[str], year: int, **fields: object) -> bool:
    only = fields.pop("only", None) or (m.span(),)
    found.items.append(_Item(kind, (m.span(),), only, year, **fields))  # type: ignore[arg-type]
    return True


def _month_no(word: str) -> int | None:
    """1..12 for a month word; a lowercase "may" is the verb, not the month."""
    if word == "may":
        return None
    return _MONTH_NAMES.index(word[:3].capitalize()) + 1


def _note_name(found: _Found, word: str) -> None:
    """Names that are also months ("Aunt May 1974") are read as months; say so."""
    if word.lower() in ("may", "jan"):
        found.notes.append(f'"{word}" was read as a month; edit it if it is a name')


def _short_year(yy: int, hi: int) -> int | None:
    """The year for a two-digit year, or None when 19yy and 20yy both fit."""
    return 1900 + yy if 2000 + yy > hi else None


def _scan_decades(text: str, found: _Found, hi: int) -> str:
    def take(token: str, two: int) -> bool:
        year = _short_year(two, hi)
        if year is None:
            found.notes.append(
                f"{token} could be the {1900 + two}s or the {2000 + two}s, which is ambiguous, "
                "so no decade was guessed"
            )
        else:
            found.decades.append(year)
        return True

    def four(m: re.Match[str]) -> bool:
        found.decades.append(int(m["d"]))
        return True

    text = _blank(_RE_DECADE4, text, four)
    text = _blank(_RE_DECADE2, text, lambda m: take(m.group(0).strip(), int(m["d"])))
    return _blank(
        _RE_DECADE_WORD,
        text,
        lambda m: take(m.group(0), _DECADE_WORDS[m["d"].lower()]),
    )


def _days_in(year: int, month: int) -> int:
    leap = year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)
    return (31, 29 if leap else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)[month - 1]


def _add_day(
    found: _Found, m: re.Match[str], y: int, month: int | None, day: int, only: tuple[Span, ...]
) -> bool:
    token = m.group(0)
    if not 1 <= day <= 31:
        return False
    if month is not None and day > _days_in(y, month):
        _add(found, "single", m, y)
        found.notes.append(
            f"{token} is not a real date (there is no day {day} in {_MONTH_NAMES[month - 1]} "
            f"{y}), so only the year was guessed"
        )
        return True
    _add(found, "single", m, y, month=month, only=only)
    if month is None:
        found.notes.append(
            f"{token} could be day/month or month/day, so no month was guessed "
            "(the day is dropped; only year and month are kept)"
        )
    else:
        found.notes.append(f"the day ({day}) in {token} was dropped; only year and month are kept")
    return True


def _take_day_range(found: _Found, m: re.Match[str]) -> bool:
    month, first, last = _month_no(m["m"]), int(m["d1"]), int(m["d2"])
    year = int(m["y"])
    if month is None:
        return False
    _note_name(found, m["m"])
    if not 1 <= first < last <= _days_in(year, month):
        _add(found, "single", m, year)
        found.notes.append(
            f"{m.group(0)}: the day range {first}-{last} is not valid for "
            f"{_MONTH_NAMES[month - 1]} {year}, so only the year was guessed"
        )
        return True
    _add(found, "single", m, year, month=month, only=(m.span("y"),))  # the days stay, as above
    found.notes.append(
        f"the days ({first}-{last}) in {m.group(0)} were dropped; only year and month are kept"
    )
    return True


def _take_month_span(found: _Found, hi: int, m: re.Match[str]) -> bool:
    first, last = _month_no(m["a"]), _month_no(m["b"])
    (y1, y2) = int(m["ya"]), int(m["yb"])
    if first is None or last is None or not EARLIEST_YEAR <= y1 < y2 <= hi:
        return False
    picks = tuple(_month_picks(y1, first, y2, last))
    if len(picks) > MAX_RANGE_YEARS:
        return _add(found, "range", m, y1, last=y2)
    return _add(found, "span", m, y1, last=y2, picks=picks)


def _century_end(first: int, yy: int, hi: int) -> int | None:
    """The one year ending in yy that is not before ``first`` and not after ``hi``, if only one."""
    fits = [c + yy for c in (1900, 2000) if first <= c + yy <= hi]
    return fits[0] if len(fits) == 1 else None


def _take_short_range(found: _Found, hi: int, m: re.Match[str]) -> bool:
    first, last = _short_year(int(m["a"]), hi), _short_year(int(m["b"]), hi)
    if first is not None and last is None:
        last = _century_end(first, int(m["b"]), hi)  # "'99-'03" runs into the next century
    if first is None or last is None or last == first:
        return False  # "'74-'76" only; bare pairs like "35-40" are slide numbers
    if last < first:
        # Same policy as the four-digit path: two unrelated years are not swapped into a range
        found.notes.append(
            f"{m.group(0)}: the range ends before it starts, so it was not read as a range"
        )
        return False
    return _add(found, "range", m, first, last=last)


def _take_approx(found: _Found, m: re.Match[str]) -> bool:
    found.notes.append(f"{m.group(0)} was taken as approximate (every date here is an estimate)")
    return _add(found, "single", m, int(m["y"] or m["y2"]))


def _scan_days(text: str, found: _Found) -> str:
    def iso(m: re.Match[str]) -> bool:
        month = int(m["m"])
        if not 1 <= month <= 12:
            found.notes.append(
                f"{m.group(0)}: month {month} is not valid, so only the year {int(m['y'])} "
                "was guessed"
            )
            return _add(found, "single", m, int(m["y"]))
        return _add_day(found, m, int(m["y"]), month, int(m["d"]), (m.span(),))

    def slash(m: re.Match[str]) -> bool:
        a, b, y, whole = int(m["a"]), int(m["b"]), int(m["y"]), (m.span(),)
        if a > 12 and 1 <= b <= 12:
            return _add_day(found, m, y, b, a, whole)
        if b > 12 and 1 <= a <= 12:
            return _add_day(found, m, y, a, b, whole)
        if a == b and 1 <= a <= 12:
            return _add_day(found, m, y, a, b, whole)
        if 1 <= a <= 12 and 1 <= b <= 12:
            return _add_day(found, m, y, None, 1, whole)
        return False

    def named(m: re.Match[str]) -> bool:
        month = _month_no(m["m"])
        if month is None:
            return False
        _note_name(found, m["m"])
        # year only: the month word stays in the name, so its day stays with it (review of #191)
        return _add_day(found, m, int(m["y"]), month, int(m["d"]), (m.span("y"),))

    text = _blank(_RE_MON_DAY_RANGE, text, lambda m: _take_day_range(found, m))
    text = _blank(_RE_DAY_RANGE_MON, text, lambda m: _take_day_range(found, m))
    text = _blank(_RE_ISO, text, iso)
    text = _blank(_RE_SLASH3, text, slash)
    text = _blank(_RE_MON_DAY_YEAR, text, named)
    return _blank(_RE_DAY_MON_YEAR, text, named)


def _month_picks(y1: int, first: int, y2: int, last: int) -> list[Pick]:
    picks: list[Pick] = []
    year, month = y1, first
    while (year, month) <= (y2, last):
        picks.append((year, month))
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
        if len(picks) > MAX_RANGE_YEARS:
            break
    return picks


def _take_years(found: _Found, m: re.Match[str]) -> bool:
    first, last = int(m["a"]), m["b"]
    end = int(last) if len(last) == 4 else first // 100 * 100 + int(last)
    if len(last) == 2 and 1 <= int(last) <= 12:
        return False  # 1974-07 is a year and month
    if len(last) == 2 and int(last) == 0:
        found.notes.append(
            f"{m.group(0)}: the suffix -00 was not read as a month or a year range, "
            f"so only the year {first} was guessed"
        )
        return _add(found, "single", m, first)
    if end < first:
        found.notes.append(
            f"{m.group(0)}: the range ends before it starts, so it was not read as a range"
        )
        return False
    if end == first:
        return _add(found, "single", m, first)
    return _add(found, "range", m, first, last=end)


def _scan_ranges(text: str, found: _Found, hi: int) -> str:
    def months(m: re.Match[str]) -> bool:
        first, last = _month_no(m["a"]), _month_no(m["b"])
        if first is None or last is None or first == last:
            return False
        span = (
            tuple(range(first, last + 1))
            if first < last
            else (*range(first, 13), *range(1, last + 1))
        )
        return _add(found, "months", m, int(m["y"]), months=span, only=(m.span("y"),))

    text = _blank(_RE_MON_YEAR_RANGE, text, lambda m: _take_month_span(found, hi, m))
    text = _blank(_RE_MON_RANGE, text, months)
    text = _blank(_RE_YEAR_RANGE, text, lambda m: _take_years(found, m))
    return _blank(_RE_SHORT_RANGE, text, lambda m: _take_short_range(found, hi, m))


def _take_month_short(found: _Found, hi: int, m: re.Match[str]) -> bool:
    month, year = _month_no(m["m"]), _short_year(int(m["y"]), hi)
    if month is None or year is None:
        return False
    _note_name(found, m["m"])
    return _add(found, "single", m, year, month=month, only=(m.span("y"),))


def _take_month_year(found: _Found, m: re.Match[str]) -> bool:
    month = _month_no(m["m"])
    if month is None:
        return False
    name = m["m"] if "," in m["sep"] and m["m"].lower() in _NAME_MONTHS else ""
    if not name:
        _note_name(found, m["m"])
    return _add(found, "single", m, int(m["y"]), month=month, only=(m.span("y"),), name_month=name)


def _take_season(found: _Found, hi: int, m: re.Match[str]) -> bool:
    group = "y" if m["y"] else "yy"
    year = int(m["y"]) if m["y"] else _short_year(int(m["yy"]), hi)
    if year is None:
        return False
    return _add(found, "single", m, year, season=m["s"].lower(), only=(m.span(group),))


def _scan_singles(text: str, found: _Found, hi: int) -> str:
    def numeric(m: re.Match[str]) -> bool:
        if not 1 <= int(m["m"]) <= 12:
            if "/" in m.group(0):  # "1974-13" already got the range note
                found.notes.append(f"{m.group(0)} is not a year and month (month {int(m['m'])})")
            return False
        return _add(found, "single", m, int(m["y"]), month=int(m["m"]))

    def short(m: re.Match[str]) -> bool:
        year = _short_year(int(m["y"]), hi)
        if year is None:
            found.notes.append(
                f"{m.group(0)} could be {1900 + int(m['y'])} or {2000 + int(m['y'])}, "
                "which is ambiguous, so no year was guessed"
            )
            return True
        return _add(found, "single", m, year)

    text = _blank(_RE_MON_YEAR, text, lambda m: _take_month_year(found, m))
    text = _blank(_RE_MON_SHORT_YEAR, text, lambda m: _take_month_short(found, hi, m))
    text = _blank(_RE_NUM_YM, text, numeric)
    text = _blank(_RE_NUM_MY, text, numeric)
    text = _blank(_RE_SHORT_YEAR, text, short)
    text = _blank(_RE_APPROX, text, lambda m: _take_approx(found, m))
    return _blank(_RE_YEAR, text, lambda m: _add(found, "single", m, int(m["y"])))


def _leftovers(scanned: str, text: str, found: _Found) -> None:
    """Season and month words not next to a year; a season before a range goes with it."""
    wide = [item for item in found.items if item.kind in ("range", "span")]
    for m in _RE_SEASON.finditer(text):
        before = (i for i in wide if _RE_GAP.fullmatch(scanned, m.end(), i.start))
        item = next(before, None)
        if item is not None:
            item.season = item.season or m["s"].lower()
        else:
            found.loose_seasons.append(m["s"].lower())
    for m in _RE_MONTH_WORD.finditer(text):
        month = _month_no(m["m"])
        if month is not None:
            found.months_left.add(month)


def _scan(scanned: str, hi: int) -> _Found:
    """What ``scanned`` says about dates, each with where it was said."""
    found = _Found()
    text = scanned
    text = _scan_decades(text, found, hi)
    text = _scan_days(text, found)
    text = _scan_ranges(text, found, hi)
    text = _blank(_RE_SEASON_YEAR, text, lambda m: _take_season(found, hi, m))
    text = _scan_singles(text, found, hi)
    _leftovers(scanned, text, found)
    return found


def _years_text(years: list[int]) -> str:
    return ", ".join(str(y) for y in years)


def _from_group(first: int, last: int, hi: int, d: _Decision) -> None:
    if last - first + 1 > MAX_RANGE_YEARS:
        d.notes.append(
            f"{first}-{last}: range too wide to guess (more than {MAX_RANGE_YEARS} years)"
        )
        return
    years = list(range(first, last + 1))
    good = [y for y in years if EARLIEST_YEAR <= y <= hi]
    if len(good) < len(years):
        dropped = [y for y in years if y not in good]
        d.notes.append(
            f"dropped {_years_text(dropped)}: not a plausible year ({EARLIEST_YEAR}-{hi})"
        )
    if not good:
        return
    d.picks = [(y, None) for y in good]
    middle = years[(len(years) - 1) // 2]
    if middle not in good:
        d.notes.append(
            f"the middle year {middle} of {first}-{last} is not plausible, so no year was chosen; "
            "pick one of the choices"
        )
        return
    d.default = (middle, None)
    d.notes.append(
        f"a range of years {first}-{last}: the date is one year, so {middle} was chosen; "
        "pick another if you know it"
    )


def _month_said(found: _Found, items: list[_Item], year: int, d: _Decision) -> int | None:
    """The month said directly before ``year``, unless another month or a name makes it unsure."""
    months = sorted({i.month for i in items if i.month is not None})
    if not months:
        return None
    named = next((i.name_month for i in items if i.name_month), "")
    if named and len(months) == 1:
        d.notes.append(
            f'"{named}," may be a name, so only the year {year} was guessed; '
            "pick the month if it is one"
        )
        d.picks.append((year, months[0]))
        return None
    said = sorted({*months, *found.months_left})
    if len(said) > 1:
        names = ", ".join(_MONTH_NAMES[m - 1] for m in said)
        d.notes.append(
            f"several months ({names}) were mentioned, so only the year {year} was guessed"
        )
        d.picks.extend((year, m) for m in said)
        return None
    return months[0]


def _month_range(span: tuple[int, ...], year: int, d: _Decision) -> None:
    d.notes.append(
        f"{_MONTH_NAMES[span[0] - 1]}-{_MONTH_NAMES[span[-1] - 1]} is a range of months, so "
        f"only the year {year} was guessed; pick a month if you know it"
    )
    if span[0] > span[-1]:
        late = _MONTH_NAMES[span[0] - 1] + ("" if span[0] == 12 else "-Dec")
        d.notes.append(f"{late} may belong to {year - 1} rather than {year}")
    d.picks.extend((year, m) for m in span)


def _one_year(found: _Found, year: int, d: _Decision) -> _Decision:
    items = [i for i in found.items if i.kind in ("single", "months") and i.year == year]
    month = _month_said(found, items, year, d)
    seasons = list(dict.fromkeys(i.season for i in items if i.season))
    ranges = [i.months for i in items if i.kind == "months"]
    if month is None and not d.picks and ranges:
        _month_range(ranges[0], year, d)
    elif month is None and not d.picks and seasons:
        d.picks.extend(_season_picks(seasons, year, d.notes))
        d.season = seasons[0] if len(seasons) == 1 else ""
    d.default = (year, month)
    for item in items:
        whole = (month is not None and item.month == month) or (
            bool(d.season) and item.season == d.season
        )
        d.used.extend(item.full if whole else item.year_only)
    return d


def _season_picks(seasons: list[str], year: int, notes: list[str]) -> list[Pick]:
    names = list(dict.fromkeys(seasons))
    picks: list[int] = []
    for name in names:
        picks.extend(m for m in _SEASONS[name] if m not in picks)
    label = " and ".join(names)
    note = (
        f"{label} is not a month, so only the year {year} was guessed; pick a month if you know it"
    )
    if "winter" in names:
        note += (
            f". Winter spans two calendar years, so Dec, Jan and Feb of {year} are offered; "
            "the December may belong to the year before"
        )
    notes.append(note)
    return [(year, m) for m in picks]


def _span_months(span: tuple[Pick, ...], d: _Decision) -> None:
    """Months across a year boundary are a range of years; the months are offered."""

    def name(pick: Pick) -> str:
        return f"{_MONTH_NAMES[(pick[1] or 1) - 1]} {pick[0]}"

    d.notes.append(
        f"{name(span[0])}-{name(span[-1])} is a range of months, so no month was guessed; "
        "pick one if you know it"
    )
    d.picks = list(span)


def _season_with_range(season: str) -> str:
    note = f"{season} is not a month, so no month was guessed"
    if season == "winter":
        note += ". Winter spans two calendar years, so the December may belong to the year before"
    return note


def _no_year(found: _Found, hi: int, d: _Decision) -> _Decision:
    decades = sorted(set(found.decades))
    if len(decades) > 1:
        d.notes.append(f"more than one decade mentioned ({', '.join(f'{x}s' for x in decades)})")
    elif decades:
        years = [y for y in range(decades[0], decades[0] + 10) if EARLIEST_YEAR <= y <= hi]
        if not years:
            where = "before" if decades[0] < EARLIEST_YEAR else "after"
            limit = EARLIEST_YEAR if where == "before" else hi
            d.notes.append(f"the {decades[0]}s: no choices, {where} {limit}")
            return d
        if len(years) < 10:
            d.notes.append(f"dropped years outside {EARLIEST_YEAR}-{hi} from the {decades[0]}s")
        d.notes.append(
            f"the {decades[0]}s is a decade, too broad for one date: pick one year from the choices"
        )
        d.picks = [(y, None) for y in years]
    elif found.loose_seasons:
        d.notes.append(f"{found.loose_seasons[0]} found but no year, so no date was guessed")
    return d


def _covering(found: _Found) -> _Item | None:
    """The one range of years or months that holds every year said, if there is one."""
    wide = [i for i in found.items if i.kind in ("range", "span")]
    if len(wide) != 1:
        return None
    item = wide[0]
    if all(item.year <= y <= item.last for i in found.items for y in i.years()):
        return item
    return None


def _from_item(found: _Found, item: _Item, hi: int, d: _Decision) -> _Decision:
    if item.kind in ("single", "months"):
        return _one_year(found, item.year, d)
    _from_group(item.year, item.last, hi, d)
    if item.season:
        d.notes.append(_season_with_range(item.season))
    if item.kind == "span" and d.default is not None:
        _span_months(item.picks, d)
    if d.default is not None:
        d.years = (item.year, item.last)
        inside = [
            i
            for i in found.items
            if i is not item and all(item.year <= y <= item.last for y in i.years())
        ]
        d.used.extend([*item.full, *(span for i in inside for span in i.year_only)])
    return d


def _good_years(found: _Found, hi: int, notes: list[str]) -> list[int]:
    years = {y for item in found.items for y in item.years()}
    good = sorted(y for y in years if EARLIEST_YEAR <= y <= hi)
    bad = sorted(years - set(good))
    if bad:
        notes.append(f"{_years_text(bad)}: not a plausible year (must be {EARLIEST_YEAR}-{hi})")
    return good


def _conflict(good: list[int], d: _Decision) -> None:
    shown = good[:MAX_CONFLICT_YEARS]
    d.notes.append(
        f"more than one year mentioned ({_years_text(good)}) and they are not joined by - or /, "
        + ("so the first date said was used" if d.default else "so no date was guessed")
        + "; pick another if you know it"
        + (f" (only the first {MAX_CONFLICT_YEARS} are offered)" if len(good) > len(shown) else "")
    )
    picks = dict.fromkeys([*d.picks, *((y, None) for y in shown)])
    d.picks = list(picks)[:MAX_RANGE_YEARS]


def _decide(found: _Found, hi: int) -> _Decision:
    d = _Decision(notes=list(found.notes))
    if not found.items:
        return _no_year(found, hi, d)
    whole = _covering(found)
    if whole is not None:
        return _from_item(found, whole, hi, d)
    good = _good_years(found, hi, d.notes)
    if not good:
        return d
    said = [i for i in found.items if any(EARLIEST_YEAR <= y <= hi for y in i.years())]
    _from_item(found, min(said, key=lambda i: i.start), hi, d)
    if len(good) > 1:
        _conflict(good, d)
    return d


def _convention(text: str) -> re.Match[str] | None:
    """The date part of a name already in the owner's convention, or None."""
    if text != text.lower() or not any(ch.isalpha() for ch in text):
        return None
    if not _RE_CONVENTION_SHAPE.fullmatch(text):
        return None
    m = _RE_CONVENTION_DATE.match(text)
    return m if m and (m.end() == len(text) or text[m.end()] in "-+") else None


def _read_convention(m: re.Match[str], hi: int) -> _Decision:
    """The date of a convention name, read from its date part only."""
    d = _Decision()
    if m["a"]:
        first = _short_year(int(m["a"]), hi)
        last = None if first is None else _century_end(first, int(m["b"]), hi)
        if first is None or last is None or last <= first:
            d.notes.append(f"{m.group(0)} is not a range of years, so no date was guessed")
            return d
        _from_group(first, last, hi, d)
        d.years = (first, last)
        return d
    digits = m["y"] or m["y4"]
    year = int(digits) if len(digits) == 4 else _short_year(int(digits), hi)
    if year is None or not EARLIEST_YEAR <= year <= hi:
        d.notes.append(f"{digits} is not a year that can be read, so no date was guessed")
        return d
    month = _MONTH_NAMES.index(m["m"][:3].capitalize()) + 1 if m["m"] else None
    if m["s"]:
        d.picks = _season_picks([m["s"]], year, d.notes)
        d.season = m["s"]
    d.default = (year, month)
    return d


def _estimate(pick: Pick) -> EstimatedDate | None:
    try:
        return EstimatedDate(*pick)
    except ValueError:
        return None


def _description(text: str) -> tuple[str, list[str]]:
    flat = " ".join(unicodedata.normalize("NFC", text).split())
    if len(flat) <= MAX_DESCRIPTION:
        return flat, []
    return flat[:MAX_DESCRIPTION].rstrip(), [f"description cut to {MAX_DESCRIPTION} characters"]


@dataclass(frozen=True)
class Reading:
    """One reading of the typed text: the guess for the form, and what a folder name needs."""

    guess: BatchGuess
    scanned: str = ""  # the text read for dates: one line, a line break kept as " ; "
    rest: str = ""  # ``scanned`` with what the saved date stands for blanked out
    years: tuple[int, int] | None = None  # the range of years the date was read from
    season: str = ""  # the one season said next to the year, when no month is saved
    kept: bool = False  # already a name in the owner's convention: keep it as typed


def _flat(text: str) -> str:
    lines = (" ".join(line.split()) for line in unicodedata.normalize("NFC", text).splitlines())
    return " ; ".join(line for line in lines if line)


def _without(text: str, spans: list[Span]) -> str:
    chars = list(text)
    for start, end in spans:
        chars[start:end] = " " * (end - start)
    return "".join(chars)


def read_text(text: str, *, this_year: int) -> Reading:
    """Read what the owner typed once, for the form's guess and the folder name. Never raises."""
    if not isinstance(text, str):
        return Reading(BatchGuess("", None))
    head = text[: MAX_SCAN_CHARS * 4]  # a huge paste must not cost a keystroke
    flat = _flat(head)
    if not flat:
        return Reading(BatchGuess("", None))
    hi = this_year - LATEST_YEAR_BACK
    scanned = flat[:MAX_SCAN_CHARS]
    kept = _convention(scanned)
    d = _read_convention(kept, hi) if kept else _decide(_scan(scanned, hi), hi)
    guess = _guess(text, head, flat, d)
    if guess.date is None:  # nothing saved, so nothing is taken out of the words
        return Reading(guess, scanned, scanned, kept=kept is not None)
    return Reading(guess, scanned, _without(scanned, d.used), d.years, d.season, kept is not None)


def guess_batch(text: str, *, this_year: int) -> BatchGuess:
    """Propose a description and an estimated date from what the owner typed. Never raises."""
    return read_text(text, this_year=this_year).guess


def _guess(text: str, head: str, flat: str, d: _Decision) -> BatchGuess:
    description, cut = _description(head)
    notes = d.notes
    date = _estimate(d.default) if d.default is not None else None
    alternatives = tuple(e for e in map(_estimate, d.picks) if e is not None)
    if date is None and not alternatives and not notes:
        notes.append("no year found, so no date was guessed")
    if len(flat) > MAX_SCAN_CHARS or len(text) > len(head):
        notes.append(f"only the first {MAX_SCAN_CHARS} characters were read")
    return BatchGuess(description, date, alternatives, tuple(dict.fromkeys([*notes, *cut])))
