"""The folder name proposed from what the owner typed about a collection.

Convention (owner's library): date first, then topics joined by ``+``, words within a topic
joined by ``-``, lower case. Nothing is invented: no date typed, no date prefix. All names here
are invented examples."""

import pytest

from opticfilm_linux.app import quick_batch
from opticfilm_linux.batch.folder_name import folder_name, read_folder
from opticfilm_linux.batch.guess import guess_batch
from opticfilm_linux.batch.metadata import EstimatedDate as E

THIS_YEAR = 2026


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Summer 1974, Lake Como, Anna and Peter", "summer-74-lake-como+anna+peter"),
        ("July 1981, Bergen", "jul-81-bergen"),
        ("jul 81 bergen", "jul-81-bergen"),
        ("Bergen in October 1972", "oct-72-bergen"),
        ("1983, Harbor party", "1983-harbor-party"),
        ("Winter '79; ski trip; Otto & Greta", "winter-79-ski-trip+otto+greta"),
        ("Autumn 1990, Oslo", "fall-90-oslo"),
        ("Lake Como, Anna and Peter", "lake-como+anna+peter"),  # no date typed: no prefix
        ("summer, Lake Como", "summer+lake-como"),  # a season without a year stays a word
        ("March, Lisbon", "march+lisbon"),  # so does a month without a year
        # two years not joined by - or /: the first is the date, the other stays a word
        ("1974 or 1975, Rome", "1974-1975+rome"),
        # two months: only the year is saved, so both months stay words
        ("June and July 1974, Rome", "1974-june+july+rome"),
        ("Grandma's 70th birthday, 1988", "1988-grandmas-70th-birthday"),
        ("Ålesund, Ærø", "ålesund+ærø"),  # letters outside ASCII are kept
        ("", ""),
        ("  ,, ;  ", ""),
        ("1974", "1974"),
    ],
)
def test_folder_names_follow_the_owners_convention(text, expected):
    assert folder_name(text, this_year=THIS_YEAR) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # a name already in the convention comes back unchanged, and typing it out agrees
        ("oct-72-harbor+ann-lee+foxes", "oct-72-harbor+ann-lee+foxes"),
        ("October 72, harbor, ann lee, foxes", "oct-72-harbor+ann-lee+foxes"),
        ("Oct 1972, harbor, ann lee, foxes", "oct-72-harbor+ann-lee+foxes"),
        ("Oct '72 harbor", "oct-72-harbor"),
        ("harbor + ann lee 1972", "1972-harbor+ann-lee"),  # a typed + separates topics
        # numeric and written dates: never digits run together
        ("10/15/1972 harbor", "oct-72-harbor"),
        ("1972-10-15, harbor", "oct-72-harbor"),
        ("15 October 1972, harbor", "oct-72-harbor"),
        ("Oct-72 harbor", "oct-72-harbor"),
        ("Sept.1972 Rome", "sep-72-rome"),
        ("Oct. 1972, Rome", "oct-72-rome"),
        ("1972-1974, harbor", "72-74-harbor"),
        ("1972/73 harbor", "72-73-harbor"),
        # punctuation inside words separates them
        ("Ann Smith-Jones, 1972", "1972-ann-smith-jones"),
        ("St.Moritz/Davos 1972", "1972-st-moritz+davos"),
        ("Dr. J.R. Ewing", "dr-j-r-ewing"),
        # names that look like months or seasons stay words unless next to a year or day
        ("Aunt May, 1972", "1972-aunt-may"),
        ("April and Peter, 1974", "1974-april+peter"),
        ("May and June Smith, 1972", "1972-may+june-smith"),
        ("Spring Lake, July 1972", "jul-72-spring-lake"),
        ("Winter Park, 1972", "1972-winter-park"),
        ("Mar del Plata, 1972", "1972-mar-del-plata"),
        ("summer of 1972, Rome", "summer-72-rome"),
        # a day, not a year: "june-30" would read back as June 1930, so "+" joins it
        ("June 30 party", "june+30-party"),
        # no house-number rules: the first year said is the date, shown beside the name
        ("House at 1950 Main Street, 1972", "1950-house-at-main-street+1972"),
        ("Hotel 2000, 1972", "2000-hotel+1972"),
        ("1972, 1975, harbor", "1972-1975+harbor"),
        # when no date is saved, the words stay as typed
        ("1970s, harbor", "1970s+harbor"),
    ],
)
def test_the_reviewed_cases(text, expected):
    assert folder_name(text, this_year=THIS_YEAR) == expected


@pytest.mark.parametrize(
    "text",
    [
        "October 72, harbor",
        "10/15/1972 harbor",
        "1972-1974, harbor",
        "Aunt May, 1972",
        "Spring Lake, July 1972",
        "House at 1950 Main Street, 1972",
        "1972, 1975, harbor",
        "harbor",
    ],
)
def test_the_folder_and_the_saved_date_come_from_one_reading(text):
    read = read_folder(text, this_year=THIS_YEAR)
    assert read.date == guess_batch(text, this_year=THIS_YEAR).date
    assert read.name == folder_name(text, this_year=THIS_YEAR)


@pytest.mark.parametrize(
    ("text", "expected", "date"),
    [
        # the review's cases (#181)
        ("Beach house 1972, developed 1973", "1972-beach-house+developed-1973", E(1972)),
        ("Lake house 1972", "1972-lake-house", E(1972)),
        ("Harbor in July, 1972", "jul-72-harbor", E(1972, 7)),
        ("July, 1972", "jul-72", E(1972, 7)),
        ("summer 1974", "summer-74", E(1974)),
        ("Summer, 1974, Lake Como", "summer-74-lake-como", E(1974)),
        ("Lake Como in summer, 1974", "summer-74-lake-como", E(1974)),
        ("1972-73", "72-73", E(1972)),
        ("1972/1973", "72-73", E(1972)),
        ("1972 to 1974, harbor", "1972-to-1974+harbor", E(1972)),
        ("Mexico 1968 and 1970", "1968-mexico+1970", E(1968)),
        ("Rome 1972-73 and Oslo 1975", "72-73-rome+oslo-1975", E(1972)),
        # a month that may be a first name before a comma: the year only, the words kept
        ("April, May and Bob 1975", "1975-april+may+bob", E(1975)),
        ("Aunt May, 1972", "1972-aunt-may", E(1972)),
        ("Trip to Rome in May, 1972", "1972-trip-to-rome-in-may", E(1972)),
        ("Aunt May 1972", "may-72-aunt", E(1972, 5)),  # no comma: the month, with a note
        # two months: the year only
        ("Oct/Nov 1972 harbor", "1972-oct+nov-harbor", E(1972)),
        ("Oct 1972, Dec 1972, harbor", "1972-oct+dec+harbor", E(1972)),
        ("1979 September", "1979-september", E(1979)),  # after the year: a word
        # the year is taken out of the words once, never doubled
        ("1974 and again 1974", "1974-again", E(1974)),
        ("Harbor 1974, Ann 1974", "1974-harbor+ann", E(1974)),
        # numeric dates never leave digits run together
        ("10/15/1972 harbor", "oct-72-harbor", E(1972, 10)),
        ("1972.10.15 harbor", "1972-10-15-harbor", E(1972)),
        # two digits only where they read back as one year
        ("Oct 2005, beach", "oct-2005-beach", E(2005, 10)),
        ("Summer 1920", "summer-1920", E(1920)),
    ],
)
def test_the_simplified_rules(text, expected, date):
    read = read_folder(text, this_year=THIS_YEAR)
    assert (read.name, read.date) == (expected, date)


@pytest.mark.parametrize(
    ("name", "date"),
    [
        ("summer-1974-harbor-1974+ann+bob", E(1974)),
        ("oct-72-harbor+ann-lee+foxes", E(1972, 10)),
        ("oct-1972-harbor", E(1972, 10)),
        ("summer-74-harbor+ann+bob", E(1974)),
        ("72-74-harbor+ann", E(1973)),
        ("may-68-picnic+june", E(1968, 5)),  # lower case "may" is a month in a name
        ("1972-74-harbor", E(1972)),  # the date part is "1972"; the rest is kept
        ("sep-05-school", None),  # 1905 or 2005: no date, the name still kept
    ],
)
def test_a_name_in_the_convention_is_kept_byte_for_byte_and_dated_from_its_first_part(name, date):
    read = read_folder(name, this_year=THIS_YEAR)
    assert read.name == name
    assert read.date == date
    assert guess_batch(name, this_year=THIS_YEAR).date == date


def test_combining_marks_survive():
    assert folder_name("नमस्ते 1972", this_year=THIS_YEAR) == "1972-नमस्ते"
    assert folder_name("Cafe\u0301 1972", this_year=THIS_YEAR) == "1972-café"


def test_a_bare_two_digit_number_is_not_read_as_a_year():
    assert folder_name("74 slides from the lake", this_year=THIS_YEAR) == "74-slides-from-the-lake"


def test_slashes_dots_and_controls_never_reach_the_name():
    name = folder_name("../etc/passwd, .hidden\x00, a/b\\c")
    assert "/" not in name and "\\" not in name and "\x00" not in name
    assert not name.startswith(".")


def test_a_long_description_is_cut_at_a_separator_and_says_so():
    reading = read_folder("Summer 1974, " + ", ".join(f"Topic number {n}" for n in range(30)))
    assert len(reading.name) <= quick_batch.MAX_FOLDER  # the form's own limit
    assert reading.name.startswith("summer-74-") and not reading.name.endswith(("-", "+"))
    assert reading.cut


def test_a_name_up_to_the_forms_limit_is_kept_whole():
    text = "Summer 1974, " + ", ".join(f"topic {n}" for n in range(12))
    reading = read_folder(text, this_year=THIS_YEAR)
    assert 64 < len(reading.name) <= quick_batch.MAX_FOLDER
    assert reading.name.endswith("+topic-11") and not reading.cut
    assert quick_batch.folder_problem(reading.name) == ""


@pytest.mark.parametrize("length", [80, 120, 130])
def test_a_long_name_in_the_convention_is_never_cut(length):
    """Typed in the owner's own convention, it is kept byte for byte; one the form cannot take
    is refused by the form with a reason, never shortened without a word."""
    text = "summer-1974-" + "+".join(["harbor"] * 40)
    text = text[:length].rstrip("+")
    reading = read_folder(text, this_year=THIS_YEAR)
    assert reading.name == text and not reading.cut
    too_long = len(text) > quick_batch.MAX_FOLDER
    assert bool(quick_batch.folder_problem(reading.name)) == too_long


def test_the_result_is_deterministic():
    text = "Spring 1966, Paris, the Louvre and the river"
    assert {folder_name(text) for _ in range(5)} == {"spring-66-paris+louvre+river"}


def test_a_long_name_is_cut_to_fit_in_bytes_too():
    reading = read_folder("1974, " + " ".join(["\U00020000" * 10] * 8))
    assert len(reading.name.encode("utf-8")) <= quick_batch.MAX_FOLDER_BYTES
    assert reading.name.startswith("1974-") and reading.cut


@pytest.mark.parametrize(
    "text", ["may 72, harbor", "sep 68 lake", "72 74 harbor", "summer 68 pier", "June 30 party"]
)
def test_a_name_never_reads_back_as_a_date_the_text_did_not_save(text):
    """A free-text name that happens to start like a convention date is not read as one."""
    reading = read_folder(text, this_year=2026)
    again = read_folder(reading.name, this_year=2026)
    assert again.date == reading.date
    assert again.name == reading.name


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("June 28 - July 5, 1972 lake", "1972-june-28-july-5+lake"),
        ("June 28 - July 5 1972", "1972-june-28-july-5"),
        ("Oct 10 and Nov 3, 1972", "1972-oct-10+nov-3"),
    ],
)
def test_a_day_stays_with_its_month_when_only_the_year_is_saved(text, expected):
    """Review of #191, point 5: when only the year is saved, the month word stays in the name, so
    its day number stays too; nothing typed is lost."""
    reading = read_folder(text, this_year=2026)
    assert reading.date == E(1972)
    assert reading.name == expected


@pytest.mark.parametrize(
    ("text", "date", "expected"),
    [
        # the corrected year was typed: it moves to the front, the old one goes back into the words
        ("Ann born 1950, party 1975", E(1975), "1975-ann-born-1950+party"),
        ("House at 1950 Main Street, 1972", E(1972), "1972-house-at-1950-main-street"),
        # a month typed with the corrected year goes with it
        ("Ann born 1950, party June 1975", E(1975, 6), "jun-75-ann-born-1950+party"),
        # a date the text does not hold: every word stays and the date goes in front
        ("Ann born 1950, party 1975", E(1976), "1976-ann-born-1950+party-1975"),
        ("Ann born 1950, party 1975", E(1976, 3), "mar-76-ann-born-1950+party-1975"),
        # no date saved: no prefix, every word as typed
        ("Ann born 1950, party 1975", None, "ann-born-1950+party-1975"),
    ],
)
def test_a_corrected_date_rebuilds_the_prefix(text, date, expected):
    assert read_folder(text, this_year=THIS_YEAR, date=date).name == expected


@pytest.mark.parametrize(
    "text",
    ["Summer 1974, Lake Como", "1974-1976, Rome", "June 28 - July 5, 1972 lake", "Autumn 1990"],
)
def test_the_date_the_text_gives_keeps_the_name_it_would_get(text):
    """Seasons, year ranges and days stay as read when the date is the one the text gives."""
    guessed = read_folder(text, this_year=THIS_YEAR)
    assert read_folder(text, this_year=THIS_YEAR, date=guessed.date).name == guessed.name


def test_a_name_typed_in_the_convention_is_kept_whatever_the_date():
    text = "summer-1974-harbor+ann+bob"
    assert read_folder(text, this_year=THIS_YEAR, date=E(1975)).name == text


def test_a_rebuilt_name_never_starts_like_a_date_the_form_does_not_save():
    assert read_folder("May 72, harbor", this_year=THIS_YEAR, date=E(1980)).name == (
        "1980-may-72+harbor"
    )
    assert read_folder("May 72, harbor", this_year=THIS_YEAR, date=None).name == "may+72+harbor"
