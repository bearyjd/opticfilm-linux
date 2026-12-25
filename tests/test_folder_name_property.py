"""Property: the folder name and the saved date come from one reading and always agree.

Over every description from the #181 review probes plus a few hundred invented combinations of
places, names, months, seasons, years and punctuation: the name's date prefix says the saved
date, the year is never in the name twice, and a name in the convention comes back unchanged.
All names here are invented."""

import random
import re

import pytest

from opticfilm_linux.batch.folder_name import MONTH_LABELS, folder_name, read_folder
from opticfilm_linux.batch.guess import guess_batch, read_text

THIS_YEAR = 2026

PROBES = """oct-72-harbor+ann-lee+foxes
summer-1974-harbor-1974+ann+bob
summer-74-harbor+ann+bob
1972-harbor+ann
72-74-harbor+ann
jul-81-bergen
fall-90-oslo
may-68-picnic+june
dec-99-party
christmas-72+ann
harbor+ann
sep-05-school
jan-1972-harbor
1972-74-harbor
1972-10-harbor
oct-72
October 72, harbor, ann lee, foxes
Oct 1972 harbor
10/15/1972 harbor
15/10/1972 harbor
1972-10-15 harbor
10/72 harbor
10-72 harbor
15 October 1972, harbor
Oct-72 harbor
Sept.1972 harbor
1972-1974 harbor
1972/73 harbor
1972 to 1974, harbor
between 1972 and 1974, harbor
Smith-Jones 1972
St.Moritz/Davos 1972
Aunt May, 1972
April and Peter, 1974
Spring Lake, July 1972
Winter Park, 1972
Winter Park 1972
Spring Lake 1972
Aunt May 1972
visit to Aunt May 1972
Aunt April 1974
April 1974
House at 1950 Main Street, 1972
Hotel 2000, 1972
Hotel 2000
1950 Main Street
Christmas 1972
Christmas 72
Christmas '72, Rome
New Year 1972/73
Dec 1972 - Jan 1973, Rome
June-July 1974, Rome
June to August 1974, lake
July 4 1976, parade
July 4th, 1976 parade
4 July 76, parade
the 4th of July 1976
early 70s, harbor
1970s, harbor
70s harbor
summer 1974 to spring 1975, lake
summer 74 lake
summer '74, lake
Easter 1975, grandma's house
Harbor, Oct 72
harbor October 1972 with ann
Ann's 5th birthday, March 3 1975
Ann born 1950, party 1975
1975 Ann and Bob wedding
wedding 6/7/75
wedding 6.7.75
Oct 1972 and Nov 1972, harbor
Oct 1972, Dec 1972, harbor
Oct/Nov 1972 harbor
circa 1972, harbor
around 1972 harbor
ca. 1972 harbor
1972?, harbor
Oct 1972? harbor
maybe 1972 or 1973, harbor
Class of 1965 reunion, 1975
Route 66, 1972
Expo 67, Montreal
Expo 67, July 1967
Apollo 11, July 1969
Box 12, 1972
Roll 3 Oct 72 harbor
1972 slides 1-36
24 slides, May 1972
harbor 1972, box 7
World Fair 1964-65
1964-65 World Fair
1964-1965
Mexico 1968 and 1970
Mexico 1968, 1970
Mexico 1968 & Peru 1970
March on Washington, 1963
march 1963
Spring break 1984
spring break, March 1984
Fall River, 1972
Fall River 1972
summer camp 1972
August Smith 1972
Lake house summer 1972 and winter 1973
12/25/72 Christmas
25.12.1972 xmas
1972.10.15 harbor
19721015 harbor
Oct 15, harbor
June, lake
Summer of 69
summer of '69
sommer 1972
Oct. '72 — harbor
1974, Lake Como; July
Lake Como 1974, July
July, Lake Como 1974
2004 beach trip
Jan 05, beach
Jan 05 beach
AT&T picnic 1972
R&R 1972
TWA 747 flight 1972
1972-73 school year
school year 72-73
72-73 school year
Bob & Ann's wedding Sept 21, 1968
sept 21 1968 wedding
1968 sept wedding
1968, sept, wedding
Lake house 1972
Beach house 1972, Ann
Beach house 1972 and 1973
Beach house 1972, developed 1973
Open house 1975, school
White House 1974
Town hall 1972, wedding
Golden Gate 1972
Brighton Pier 1972
Grand Hotel 1972
Hotel 1972
Dining room 1972
Guest room 1972, new baby
1972 Abbey Road
1972 Ocean Drive, Ann
1975 trip down Lake Street
1974 Smith Court, moving day
1974 Harbor Way
Summer at the lake house 1972
summer 1972 lake house
Lake house, summer 1972
Lake house, 1972
Lake house Oct 1972
Lake house '72
Carousel 1972
Tray 3, 1972
Box 1972
Slides 1972, harbor
Slides 1972-1974
Ann's slides 1972
Harbor in July, 1972
Trip to Rome in May, 1972
Rome May, 1972
Rome, May, 1972
Summer, 1974, Lake Como
Lake Como, summer, 1974
Lake Como in summer, 1974
summer-1974-harbor+ann
fall-1968-harbor+ann
winter-1979-ski+otto
oct-1972-harbor
1974-harbor+ann
summer 74, harbor
fall 68 harbor
Winter 79, ski
summer-74-harbor
Christmas 72, Ann
Ann and Bob, 72
harbor '72
May 72 harbor
May 72, harbor
may 72, harbor
may-72-harbor
may 1972, harbor
may-1972-harbor
June 25 72
Oct 5 72 harbor
Oct 5, '72 harbor
5 Oct 72 harbor
10/5/72 harbor
June and July 1974, Rome
Jan 80, ski
Jan 20, ski
Mar 25 party
Oct 30, 1972 harbor
Sunday Oct 8 1972
Feb-01-1972 harbor
01-Feb-1972 harbor
10-15-1972 harbor
10-15-72 harbor
1972 Oct 15 harbor
1972 October-November
Ann (b. 1950) and Bob, 1972
Rome 1972 + Oslo 1973
Rome 1972; Oslo 1973
Rome 1972-73 and Oslo 1975
April, May and Bob 1975""".split("\n")

PLACES = ["harbor", "Lake Como", "Rome", "the lake house", "Oslo", "Bergen", "Beach house"]
PLACES += ["Hotel Miramar", "Spring Lake", "Fall River", "Winter Park", "Main Street"]
NAMES = ["Ann", "Bob", "Otto", "Greta", "May", "April", "June", "Ann Lee", "Aunt May"]
MONTHS = ["Jan", "February", "Mar", "April", "May", "June", "July", "Aug", "Sept", "Oct", "Dec"]
SEASONS = ["summer", "Winter", "fall", "autumn", "Spring"]
TEMPLATES = [
    "{place}, {month} {year}",
    "{place}, {month}, {year}",
    "{month} {year}, {place}, {name} and {name2}",
    "{season} {year}, {place}, {name}",
    "{place} in {season}, {year}",
    "{place} {year}, {name}",
    "{place} {year} and {year2}",
    "{place} {year}, {name} {year2}",
    "{year}-{yy2} {place}",
    "{year}/{year2}, {place}",
    "{place} in {month}, {year}",
    "{name}'s party {year}",
    "{month} and {month2} {year}, {place}",
    "{year} {place}; {name}",
    "{year}, {place}, {month}",
    "{name}, {month2} and {name2} {year}",
    "{place} {year} {year}",
    "{season} '{yy}, {place} + {name}",
    "{month} '{yy} {place}",
    "{place} {month}-{yy}",
    "{month} {day}, {year} {place}",
    "{day}/{month_no}/{year} {place}",
]


def _generated(count: int = 400) -> list[str]:
    rng = random.Random(181)
    texts = []
    for _ in range(count):
        year = rng.choice([rng.randrange(1940, 2000), rng.randrange(1900, 2025)])
        year2 = rng.choice([year, year + 1, rng.randrange(1940, 2000)])
        fields = {
            "place": rng.choice(PLACES),
            "name": rng.choice(NAMES),
            "name2": rng.choice(NAMES),
            "month": rng.choice(MONTHS),
            "month2": rng.choice(MONTHS),
            "season": rng.choice(SEASONS),
            "year": year,
            "year2": year2,
            "yy": f"{year % 100:02d}",
            "yy2": f"{(year + rng.randrange(1, 4)) % 100:02d}",
            "day": rng.randrange(1, 29),
            "month_no": rng.randrange(1, 13),
        }
        texts.append(rng.choice(TEMPLATES).format(**fields))
    return texts


def _conventions(count: int = 120) -> list[str]:
    rng = random.Random(1974)
    names = []
    for _ in range(count):
        year = rng.randrange(1940, 2000)
        date = rng.choice(
            [
                f"{rng.choice(MONTH_LABELS)}-{year % 100:02d}",
                f"{rng.choice(MONTH_LABELS)}-{year}",
                f"{rng.choice(['summer', 'winter', 'fall', 'spring'])}-{year % 100:02d}",
                f"{rng.choice(['summer', 'winter'])}-{year}",
                f"{year % 100:02d}-{(year + 2) % 100:02d}",
                str(year),
            ]
        )
        words = [rng.choice(["harbor", "ann", "bob", "lake-como", "rome", "ann-lee", "otto"])]
        words += rng.sample(["foxes", "greta", "picnic", str(year), "boat"], rng.randrange(0, 3))
        names.append(f"{date}-{'+'.join(words)}")
    return names


CASES = PROBES + _generated() + _conventions()
_PREFIX = re.compile(
    rf"(?:(?P<m>{'|'.join(MONTH_LABELS)})|(?P<s>summer|winter|fall|spring))-(?P<y>\d{{4}}|\d{{2}})"
    r"|(?P<a>\d{2})-(?P<b>\d{2})|(?P<y4>\d{4})"
)


def _same_year(digits: str, year: int) -> bool:
    return int(digits) == (year if len(digits) == 4 else year % 100)


def _check_prefix(name: str, date) -> None:
    """The name's date part says ``date``."""
    m = _PREFIX.match(name)
    assert m and (m.end() == len(name) or name[m.end()] in "-+"), name
    if m["a"]:
        first, last = int(m["a"]), int(m["b"])
        assert date.month is None
        assert (date.year - first) % 100 <= (last - first) % 100
    elif m["y4"]:
        assert (date.month, int(m["y4"])) == (None, date.year)
    else:
        assert _same_year(m["y"], date.year)
        assert (MONTH_LABELS.index(m["m"]) + 1 if m["m"] else None) == date.month


def test_the_property_runs_over_a_large_list():
    assert len(set(PROBES)) >= 207  # every description in the review probes
    assert len(set(CASES)) >= 600


@pytest.mark.parametrize("text", CASES)
def test_the_folder_name_and_the_saved_date_always_agree(text):
    read = read_folder(text, this_year=THIS_YEAR)
    reading = read_text(text, this_year=THIS_YEAR)
    assert read.date == guess_batch(text, this_year=THIS_YEAR).date  # one reading
    assert folder_name(read.name, this_year=THIS_YEAR) == read.name  # a name stays a name
    if reading.kept:
        assert read.name == " ".join(text.split())  # byte for byte
    if read.date is None:
        return
    _check_prefix(read.name, read.date)
    if reading.kept:
        return
    first, last = reading.years or (read.date.year, read.date.year)
    prefix_tokens = 1 if read.name.split("-")[0] == str(first) else 2
    body = re.split(r"[-+]", read.name)[prefix_tokens:]
    assert not any(str(y) in body for y in range(first, last + 1)), read.name  # never doubled


@pytest.mark.parametrize("name", _conventions())
def test_a_convention_name_round_trips_unchanged_with_the_date_of_its_first_part(name):
    read = read_folder(name, this_year=THIS_YEAR)
    assert read.name == name
    assert read.date is not None
    _check_prefix(name, read.date)
