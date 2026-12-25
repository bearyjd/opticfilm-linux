"""The folder name proposed from what the owner typed about a collection.

Convention (owner's library): date first, then topics joined by ``+``, words within a topic
joined by ``-``, lower case. Nothing is invented: no date typed, no date prefix. All names here
are invented examples."""

import pytest

from opticfilm_linux.batch.folder_name import folder_name, read_folder
from opticfilm_linux.batch.guess import guess_batch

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
        ("1974 or 1975, Rome", "74-75-rome"),  # two typed years: their range, nothing between
        # the form's date is July 1974 (read from "July 1974"), so the folder says so too
        ("June and July 1974, Rome", "jul-74-june+rome"),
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
        ("June 30 party", "june-30-party"),  # a day, not a year
        # a house number or a hotel's name is not a second year
        ("House at 1950 Main Street, 1972", "1972-house-at-1950-main-street"),
        ("Hotel 2000, 1972", "1972-hotel-2000"),
        # when unsure, the words stay as typed
        ("1970s, harbor", "1970s+harbor"),
        ("1972, 1975, harbor", "1972+1975+harbor"),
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


def test_combining_marks_survive():
    assert folder_name("नमस्ते 1972", this_year=THIS_YEAR) == "1972-नमस्ते"
    assert folder_name("Cafe\u0301 1972", this_year=THIS_YEAR) == "1972-café"


def test_a_bare_two_digit_number_is_not_read_as_a_year():
    assert folder_name("74 slides from the lake", this_year=THIS_YEAR) == "74-slides-from-the-lake"


def test_slashes_dots_and_controls_never_reach_the_name():
    name = folder_name("../etc/passwd, .hidden\x00, a/b\\c")
    assert "/" not in name and "\\" not in name and "\x00" not in name
    assert not name.startswith(".")


def test_a_long_description_is_cut_at_a_separator():
    name = folder_name("Summer 1974, " + ", ".join(f"Topic number {n}" for n in range(30)))
    assert len(name) <= 64
    assert name.startswith("summer-74-") and not name.endswith(("-", "+"))


def test_the_result_is_deterministic():
    text = "Spring 1966, Paris, the Louvre and the river"
    assert {folder_name(text) for _ in range(5)} == {"spring-66-paris+louvre+river"}


def test_a_long_name_is_cut_to_fit_in_bytes_too():
    name = folder_name("1974, " + " ".join(["\U00020000" * 10] * 8))
    assert len(name.encode("utf-8")) <= 200 and name.startswith("1974-")
