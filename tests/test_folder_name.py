"""The folder name proposed from what the owner typed about a collection.

Convention (owner's library): date first, then topics joined by ``+``, words within a topic
joined by ``-``, lower case. Nothing is invented: no date typed, no date prefix. All names here
are invented examples."""

import pytest

from opticfilm_linux.batch.folder_name import folder_name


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
        ("summer, Lake Como", "summer-lake-como"),  # a season without a year
        ("March, Lisbon", "mar-lisbon"),  # a month without a year
        ("1974 or 1975, Rome", "74-75-rome"),  # two typed years: their range, nothing between
        ("June and July 1974, Rome", "1974-june+july+rome"),  # two months: the year only
        ("Grandma's 70th birthday, 1988", "1988-grandmas-70th-birthday"),
        ("Ålesund, Ærø", "ålesund+ærø"),  # letters outside ASCII are kept
        ("", ""),
        ("  ,, ;  ", ""),
        ("1974", "1974"),
    ],
)
def test_folder_names_follow_the_owners_convention(text, expected):
    assert folder_name(text) == expected


def test_a_bare_two_digit_number_is_not_read_as_a_year():
    assert folder_name("74 slides from the lake") == "74-slides-from-the-lake"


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
