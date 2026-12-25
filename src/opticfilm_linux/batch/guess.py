"""A deterministic, English-only proposal of a batch description and estimated date.

The owner types whatever they know ("Maine trip, summer 1974, Kodachrome"). ``guess_batch``
proposes the description (their words) and a date for the existing fields. The date is always
an ``EstimatedDate`` (a year or a year and month); what cannot be said in one is offered as
``alternatives`` the owner can pick, with ``notes`` saying why. No network, no AI, never raises.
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
_F = re.IGNORECASE | re.ASCII
_QUOTE = "['’]"
_DASH = "[-–—]"
_TO = rf"(?:{_DASH}|\bto\b|through|thru|until)"
# No comma: "Aunt May, 1972" names an aunt; a month opening its part still may ("Aug, 1962")
_SEP = r"[\s./–—-]{0,3}(?:of\s+)?"


def _mon(name: str) -> str:
    return (
        rf"(?<![A-Za-z])(?P<{name}>jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|"
        r"july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
        r"(?![A-Za-z])\.?"
    )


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
_RE_MON_YEAR_RANGE = re.compile(
    rf"{_mon('a')}{_SEP}(?P<ya>\d{{4}})\s*{_TO}\s*{_mon('b')}{_SEP}(?P<yb>\d{{4}})(?!\d)", _F
)
_RE_MON_RANGE = re.compile(
    rf"{_mon('a')}\s*(?:{_DASH}|\bto\b|through|thru)\s*{_mon('b')}{_SEP}(?P<y>\d{{4}})(?!\d)", _F
)
_RE_YEAR_RANGE = re.compile(
    rf"(?<![\d/])(?P<a>{_YEAR4})\s*(?:{_TO}|/)\s*(?P<b>{_YEAR4}|\d{{2}})(?![\d/])", _F
)
_RE_BETWEEN = re.compile(rf"\bbetween\s+(?P<a>{_YEAR4})\s+and\s+(?P<b>{_YEAR4})(?!\d)", _F)
_RE_OR = re.compile(rf"(?<!\d)(?P<a>{_YEAR4})\s+or\s+(?P<b>{_YEAR4})(?!\d)", _F)
_RE_SHORT_RANGE = re.compile(
    rf"(?<![\w'’./:-]){_QUOTE}(?P<a>\d{{2}})\s*{_TO}\s*{_QUOTE}?(?P<b>\d{{2}})(?![\w/:-])(?!\.\d)",
    _F,
)
_RE_MON_YEAR = re.compile(rf"{_mon('m')}{_SEP}(?P<y>\d{{4}})(?!\d)", _F)
_RE_MON_COMMA_YEAR = re.compile(rf"(?:^|(?<=[,;:(]))\s*{_mon('m')}\s*,\s*(?P<y>\d{{4}})(?!\d)", _F)
# A month with a two-digit year: "Oct '72", "Oct-72", "October 72"; after a space only a number
# that cannot be a day ("June 30" is a day)
_RE_MON_SHORT_YEAR = re.compile(
    rf"{_mon('m')}(?:\s*{_QUOTE}|[-–—.]|\s+(?=[4-9]\d|3[2-9]))(?P<y>\d{{2}})(?![\d])", _F
)
# A season counts as a date only next to a year: "summer 1974", "winter of '79"
_RE_SEASON = re.compile(r"\b(?P<s>spring|summer|fall|autumn|winter)\b", _F)
_RE_SEASON_YEAR = re.compile(
    rf"\b(?P<s>spring|summer|fall|autumn|winter)\b(?=\s+(?:of\s+)?(?:{_QUOTE}\d{{2}}|{_YEAR4})(?!\d))",
    _F,
)
_RE_YEAR_MON = re.compile(rf"(?<!\d)(?P<y>\d{{4}}){_SEP}{_mon('m')}", _F)
_RE_YEAR_COMMA_MON = re.compile(
    rf"(?<!\d)(?P<y>\d{{4}})\s*,\s*{_mon('m')}(?=\s*(?:$|[,;:)]))", _F
)  # "1975, July": the month ends its part
_RE_NUM_YM = re.compile(r"(?<![\d/])(?P<y>\d{4})[-/](?P<m>\d{1,2})(?![\d/-])", _F)
_RE_NUM_MY = re.compile(r"(?<![\d/.-])(?P<m>\d{1,2})/(?P<y>\d{4})(?![\d/])", _F)
_RE_SHORT_YEAR = re.compile(rf"(?<![\w'’]){_QUOTE}(?P<y>\d{{2}})(?!\d)", _F)
# a year stands alone: not glued to letters or digits, not "v1.1974", not after "555-"
_RE_APPROX = re.compile(
    r"(?:(?<![A-Za-z])(?:circa|ca|(?-i:c)|about|approx(?:imately)?|around)\b\.?\s*|~\s*)"
    rf"(?P<y>{_YEAR4})(?![A-Za-z\d])|(?<![A-Za-z\d])(?P<y2>{_YEAR4})ish\b",
    _F,
)
_RE_YEAR = re.compile(
    rf"(?<![A-Za-z\d])(?<![A-Za-z\d]\.)(?<!\b\d{{3}}-)(?P<y>{_YEAR4})(?![A-Za-z\d])", _F
)
_STREET = (
    "st|street|ave|avenue|rd|road|blvd|dr|drive|ln|lane|way|ct|court|apt|unit|suite|hwy|route|rt|"
    "no|number|nr|slides?|trays?|roll|box|carousel|page|p|hotel|room|house|flat|hall|gate|pier"
)
_RE_NUMBER_BEFORE = re.compile(rf"(?:^|[^A-Za-z])(?:{_STREET})\.?\s*#?\s*$|#\s*$", _F)
_RE_NUMBER_AFTER = re.compile(
    r"\s*(?:[A-Za-z]+\s+){0,2}(?:st|street|ave|avenue|rd|road|blvd|drive|lane|way|court)\b", _F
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
class _Found:
    singles: list[Pick] = field(default_factory=list)
    groups: list[tuple[str, int, int]] = field(default_factory=list)  # ("range"|"or", first, last)
    month_ranges: list[tuple[int, tuple[int, ...]]] = field(default_factory=list)
    spans: list[tuple[Pick, ...]] = field(default_factory=list)  # months across a year boundary
    decades: list[int] = field(default_factory=list)
    seasons: list[str] = field(default_factory=list)
    doubtful: list[int] = field(default_factory=list)  # a house number or a name like Hotel 2000
    loose_seasons: list[str] = field(default_factory=list)  # not next to a year: words, not dates
    notes: list[str] = field(default_factory=list)


def _blank(pattern: re.Pattern[str], text: str, handler: Callable[[re.Match[str]], bool]) -> str:
    """Replace each match the handler consumed with a space; leave the rest alone."""
    return pattern.sub(lambda m: " " if handler(m) else m.group(0), text)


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


def _add_day(found: _Found, y: int, month: int | None, day: int, token: str) -> bool:
    if not 1 <= day <= 31:
        return False
    if month is not None and day > _days_in(y, month):
        found.singles.append((y, None))
        found.notes.append(
            f"{token} is not a real date (there is no day {day} in {_MONTH_NAMES[month - 1]} "
            f"{y}), so only the year was guessed"
        )
        return True
    found.singles.append((y, month))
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
        found.singles.append((year, None))
        found.notes.append(
            f"{m.group(0)}: the day range {first}-{last} is not valid for "
            f"{_MONTH_NAMES[month - 1]} {year}, so only the year was guessed"
        )
        return True
    found.singles.append((year, month))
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
        found.groups.append(("range", y1, y2))
    else:
        found.spans.append(picks)
    return True


def _century_end(first: int, yy: int, hi: int) -> int | None:
    """The one year ending in yy that is not before ``first`` and not after ``hi``, if only one."""
    fits = [c + yy for c in (1900, 2000) if first <= c + yy <= hi]
    return fits[0] if len(fits) == 1 else None


def _take_short_range(found: _Found, hi: int, m: re.Match[str]) -> bool:
    first, last = _short_year(int(m["a"]), hi), _short_year(int(m["b"]), hi)
    if first is not None and last is None:
        last = _century_end(first, int(m["b"]), hi)  # "'99 to '03" runs into the next century
    if first is None or last is None or last == first:
        return False  # "'74-'76" only; bare pairs like "35-40" are slide numbers
    if last < first:
        # Same policy as the four-digit path: two unrelated years are not swapped into a range
        found.notes.append(
            f"{m.group(0)}: the range ends before it starts, so it was not read as a range"
        )
        return False
    found.groups.append(("range", first, last))
    return True


def _take_approx(found: _Found, m: re.Match[str]) -> bool:
    found.singles.append((int(m["y"] or m["y2"]), None))
    found.notes.append(f"{m.group(0)} was taken as approximate (every date here is an estimate)")
    return True


def _scan_days(text: str, found: _Found) -> str:
    def iso(m: re.Match[str]) -> bool:
        month = int(m["m"])
        if not 1 <= month <= 12:
            found.singles.append((int(m["y"]), None))
            found.notes.append(
                f"{m.group(0)}: month {month} is not valid, so only the year {int(m['y'])} "
                "was guessed"
            )
            return True
        return 1 <= month <= 12 and _add_day(found, int(m["y"]), month, int(m["d"]), m.group(0))

    def slash(m: re.Match[str]) -> bool:
        a, b = int(m["a"]), int(m["b"])
        if a > 12 and 1 <= b <= 12:
            return _add_day(found, int(m["y"]), b, a, m.group(0))
        if b > 12 and 1 <= a <= 12:
            return _add_day(found, int(m["y"]), a, b, m.group(0))
        if a == b and 1 <= a <= 12:
            return _add_day(found, int(m["y"]), a, b, m.group(0))
        if 1 <= a <= 12 and 1 <= b <= 12:
            return _add_day(found, int(m["y"]), None, 1, m.group(0))
        return False

    def named(m: re.Match[str]) -> bool:
        month = _month_no(m["m"])
        if month is not None:
            _note_name(found, m["m"])
        return month is not None and _add_day(found, int(m["y"]), month, int(m["d"]), m.group(0))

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
        found.month_ranges.append((int(m["y"]), span))
        return True

    def years(kind: str) -> Callable[[re.Match[str]], bool]:
        def take(m: re.Match[str]) -> bool:
            first, last = int(m["a"]), m["b"]
            end = int(last) if len(last) == 4 else first // 100 * 100 + int(last)
            if len(last) == 2 and 1 <= int(last) <= 12:
                return False  # 1974-07 is a year and month
            if len(last) == 2 and int(last) == 0:
                found.singles.append((first, None))
                found.notes.append(
                    f"{m.group(0)}: the suffix -00 was not read as a month or a year range, "
                    f"so only the year {first} was guessed"
                )
                return True
            if end < first and kind == "range":
                found.notes.append(
                    f"{m.group(0)}: the range ends before it starts, so it was not read as a range"
                )
                return False
            if end == first:
                found.singles.append((first, None))
            else:
                found.groups.append((kind, min(first, end), max(first, end)))
            return True

        return take

    text = _blank(_RE_MON_YEAR_RANGE, text, lambda m: _take_month_span(found, hi, m))
    text = _blank(_RE_MON_RANGE, text, months)
    text = _blank(_RE_YEAR_RANGE, text, years("range"))
    text = _blank(_RE_BETWEEN, text, years("range"))
    text = _blank(_RE_OR, text, years("or"))
    return _blank(_RE_SHORT_RANGE, text, lambda m: _take_short_range(found, hi, m))


def _take_month_short(found: _Found, hi: int, m: re.Match[str]) -> bool:
    month, year = _month_no(m["m"]), _short_year(int(m["y"]), hi)
    if month is None or year is None:
        return False
    _note_name(found, m["m"])
    found.singles.append((year, month))
    return True


def _scan_singles(text: str, found: _Found, hi: int) -> str:
    def month_year(m: re.Match[str]) -> bool:
        month = _month_no(m["m"])
        if month is None:
            return False
        _note_name(found, m["m"])
        found.singles.append((int(m["y"]), month))
        return True

    def numeric(m: re.Match[str]) -> bool:
        if not 1 <= int(m["m"]) <= 12:
            if "/" in m.group(0):  # "1974-13" already got the range note
                found.notes.append(f"{m.group(0)} is not a year and month (month {int(m['m'])})")
            return False
        found.singles.append((int(m["y"]), int(m["m"])))
        return True

    def short(m: re.Match[str]) -> bool:
        year = _short_year(int(m["y"]), hi)
        if year is None:
            found.notes.append(
                f"{m.group(0)} could be {1900 + int(m['y'])} or {2000 + int(m['y'])}, "
                "which is ambiguous, so no year was guessed"
            )
        else:
            found.singles.append((year, None))
        return True

    text = _blank(_RE_MON_YEAR, text, month_year)
    text = _blank(_RE_MON_COMMA_YEAR, text, month_year)
    text = _blank(_RE_MON_SHORT_YEAR, text, lambda m: _take_month_short(found, hi, m))
    text = _blank(_RE_YEAR_MON, text, month_year)
    text = _blank(_RE_YEAR_COMMA_MON, text, month_year)
    text = _blank(_RE_NUM_YM, text, numeric)
    text = _blank(_RE_NUM_MY, text, numeric)
    text = _blank(_RE_SHORT_YEAR, text, short)

    text = _blank(_RE_APPROX, text, lambda m: _take_approx(found, m))

    def plain(m: re.Match[str]) -> bool:
        before = text[max(0, m.start() - 20) : m.start()]
        if _RE_NUMBER_BEFORE.search(before) or _RE_NUMBER_AFTER.match(text, m.end()):
            found.doubtful.append(int(m["y"]))  # a year only if nothing else is (see _scan)
            return False
        found.singles.append((int(m["y"]), None))
        return True

    return _blank(_RE_YEAR, text, plain)


def _take_season(found: _Found, m: re.Match[str]) -> bool:
    found.seasons.append(m["s"].lower())
    return True


def _scan(text: str, hi: int) -> tuple[_Found, str]:
    """What ``text`` says about dates, and ``text`` with every date word that was used blanked."""
    found = _Found()
    text = _scan_decades(text, found, hi)
    text = _scan_days(text, found)
    text = _blank(_RE_SEASON_YEAR, text, lambda m: _take_season(found, m))
    text = _scan_ranges(text, found, hi)
    text = _scan_singles(text, found, hi)
    if found.doubtful and not (found.singles or found.groups or found.month_ranges or found.spans):
        found.singles.extend((year, None) for year in found.doubtful)
        found.notes.append("a number in the text was read as a year")
    elif found.doubtful:
        numbers = _years_text(sorted(set(found.doubtful)))
        found.notes.append(f"{numbers} looks like a number in a name or address, not a year")
    found.loose_seasons.extend(m["s"].lower() for m in _RE_SEASON.finditer(text))
    return found, text


def _years_text(years: list[int]) -> str:
    return ", ".join(str(y) for y in years)


def _from_group(
    group: tuple[str, int, int], hi: int, notes: list[str]
) -> tuple[Pick | None, list[Pick], list[str]]:
    kind, first, last = group
    if kind == "range" and last - first + 1 > MAX_RANGE_YEARS:
        notes.append(f"{first}-{last}: range too wide to guess (more than {MAX_RANGE_YEARS} years)")
        return None, [], notes
    years = sorted({first, last}) if kind == "or" else list(range(first, last + 1))
    good = [y for y in years if EARLIEST_YEAR <= y <= hi]
    if len(good) < len(years):
        dropped = [y for y in years if y not in good]
        notes.append(f"dropped {_years_text(dropped)}: not a plausible year ({EARLIEST_YEAR}-{hi})")
    if not good:
        return None, [], notes
    middle = years[0] if kind == "or" else years[(len(years) - 1) // 2]
    if middle not in good:
        notes.append(
            f"the middle year {middle} of {first}-{last} is not plausible, so no year was chosen; "
            "pick one of the choices"
        )
        return None, [(y, None) for y in good], notes
    default = middle
    what = "years" if kind == "or" else "a range of years"
    notes.append(
        f"{what} {first}{'/' if kind == 'or' else '-'}{last}: the date is one year, so "
        f"{default} was chosen; pick another if you know it"
    )
    return (default, None), [(y, None) for y in good], notes


def _one_year(found: _Found, year: int, notes: list[str]) -> tuple[Pick, list[Pick], list[str]]:
    months = sorted({m for y, m in found.singles if y == year and m is not None})
    ranges = [ms for y, ms in found.month_ranges if y == year]
    if len(months) == 1:
        return (year, months[0]), [], notes
    if months:
        names = ", ".join(_MONTH_NAMES[m - 1] for m in months)
        notes.append(
            f"several months ({names}) were mentioned, so only the year {year} was guessed"
        )
        return (year, None), [(year, m) for m in months], notes
    if ranges:
        span = ranges[0]
        notes.append(
            f"{_MONTH_NAMES[span[0] - 1]}-{_MONTH_NAMES[span[-1] - 1]} is a range of months, so "
            f"only the year {year} was guessed; pick a month if you know it"
        )
        if span[0] > span[-1]:
            late = _MONTH_NAMES[span[0] - 1] + ("" if span[0] == 12 else "-Dec")
            notes.append(f"{late} may belong to {year - 1} rather than {year}")
        return (year, None), [(year, m) for m in span], notes
    if found.seasons:
        return (year, None), _season_picks(found.seasons, year, notes), notes
    return (year, None), [], notes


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


def _from_span(span: tuple[Pick, ...], notes: list[str]) -> tuple[Pick, list[Pick], list[str]]:
    def name(pick: Pick) -> str:
        return f"{_MONTH_NAMES[(pick[1] or 1) - 1]} {pick[0]}"

    default = span[(len(span) - 1) // 2]
    notes.append(
        f"{name(span[0])}-{name(span[-1])} is a range of months: the date is one month, so "
        f"{name(default)} was chosen; pick another if you know it"
    )
    return default, list(span), notes


def _season_with_range(seasons: list[str]) -> str:
    names = list(dict.fromkeys(seasons))
    note = f"{' and '.join(names)} is not a month, so no month was guessed"
    if "winter" in names:
        note += ". Winter spans two calendar years, so the December may belong to the year before"
    return note


def _no_year(found: _Found, hi: int, notes: list[str]) -> tuple[None, list[Pick], list[str]]:
    decades = sorted(set(found.decades))
    if len(decades) > 1:
        notes.append(f"more than one decade mentioned ({', '.join(f'{d}s' for d in decades)})")
    elif decades:
        years = [y for y in range(decades[0], decades[0] + 10) if EARLIEST_YEAR <= y <= hi]
        if not years:
            where = "before" if decades[0] < EARLIEST_YEAR else "after"
            limit = EARLIEST_YEAR if where == "before" else hi
            notes.append(f"the {decades[0]}s: no choices, {where} {limit}")
            return None, [], notes
        if len(years) < 10:
            notes.append(f"dropped years outside {EARLIEST_YEAR}-{hi} from the {decades[0]}s")
        notes.append(
            f"the {decades[0]}s is a decade, too broad for one date: pick one year from the choices"
        )
        return None, [(y, None) for y in years], notes
    elif found.seasons or found.loose_seasons:
        season = (found.seasons or found.loose_seasons)[0]
        notes.append(f"{season} found but no year, so no date was guessed")
    return None, [], notes


def _years_said(found: _Found) -> list[int]:
    singles = [y for y, _ in found.singles] + [y for y, _ in found.month_ranges]
    return singles + sorted({y for span in found.spans for y, _ in span})


def _group_used(found: _Found) -> tuple[str, int, int] | None:
    """The one range or "or" of years the date is read from, when it holds every year said."""
    if len(found.groups) == 1:
        group = found.groups[0]
        if all(group[1] <= y <= group[2] for y in _years_said(found)):
            return group
    return None


def _decide(found: _Found, hi: int) -> tuple[Pick | None, list[Pick], list[str]]:
    notes = list(found.notes)
    singles = [y for y, _ in found.singles] + [y for y, _ in found.month_ranges]
    span_years = {y for span in found.spans for y, _ in span}
    singles += sorted(span_years)
    if _group_used(found) is not None:
        result = _from_group(found.groups[0], hi, notes)
        if found.seasons:
            result[2].append(_season_with_range(found.seasons))
        return result
    if len(found.spans) == 1 and not found.groups and set(singles) <= span_years:
        return _from_span(found.spans[0], notes)
    years = singles + [y for _, a, b in found.groups for y in (a, b)]
    if not years:
        return _no_year(found, hi, notes)
    good = sorted({y for y in years if EARLIEST_YEAR <= y <= hi})
    bad = sorted({y for y in years if not EARLIEST_YEAR <= y <= hi})
    if bad:
        notes.append(f"{_years_text(bad)}: not a plausible year (must be {EARLIEST_YEAR}-{hi})")
    if len(good) > 1:
        shown = good[:MAX_CONFLICT_YEARS]
        notes.append(
            f"more than one year mentioned ({_years_text(good)}) and they are not a range, "
            "so no date was guessed; pick one of the choices"
            + (
                f" (only the first {MAX_CONFLICT_YEARS} are offered)"
                if len(good) > len(shown)
                else ""
            )
        )
        return None, [(y, None) for y in shown], notes
    if not good:
        return None, [], notes
    return _one_year(found, good[0], notes)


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
    rest: str = ""  # ``scanned`` with every date word that was used blanked out
    years: tuple[int, int] | None = None  # the range or "or" of years the date was read from
    season: str = ""  # the one season said next to the year, if any


def _flat(text: str) -> str:
    lines = (" ".join(line.split()) for line in unicodedata.normalize("NFC", text).splitlines())
    return " ; ".join(line for line in lines if line)


def read_text(text: str, *, this_year: int) -> Reading:
    """Read what the owner typed once, for the form's guess and the folder name. Never raises."""
    if not isinstance(text, str):
        return Reading(BatchGuess("", None))
    head = text[: MAX_SCAN_CHARS * 4]  # a huge paste must not cost a keystroke
    flat = _flat(head)
    if not flat:
        return Reading(BatchGuess("", None))
    hi = this_year - LATEST_YEAR_BACK
    found, rest = _scan(flat[:MAX_SCAN_CHARS], hi)
    group, seasons = _group_used(found), set(found.seasons)
    return Reading(
        _guess(text, head, flat, found, hi),
        flat[:MAX_SCAN_CHARS],
        rest,
        group[1:] if group is not None else None,
        seasons.pop() if len(seasons) == 1 else "",
    )


def guess_batch(text: str, *, this_year: int) -> BatchGuess:
    """Propose a description and an estimated date from what the owner typed. Never raises."""
    return read_text(text, this_year=this_year).guess


def _guess(text: str, head: str, flat: str, found: _Found, hi: int) -> BatchGuess:
    description, cut = _description(head)
    default, picks, notes = _decide(found, hi)
    date = _estimate(default) if default is not None else None
    alternatives = tuple(e for e in map(_estimate, picks) if e is not None)
    if date is None and not alternatives and not notes:
        notes.append("no year found, so no date was guessed")
    if len(flat) > MAX_SCAN_CHARS or len(text) > len(head):
        notes.append(f"only the first {MAX_SCAN_CHARS} characters were read")
    return BatchGuess(description, date, alternatives, tuple(dict.fromkeys([*notes, *cut])))
