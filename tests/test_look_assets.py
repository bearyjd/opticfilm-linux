"""The display font, its licence and the app icon travel with the Python package."""

import tomllib
from importlib.resources import files
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = files("opticfilm_linux.app")
ICON = "io.github.bearyjd.OpticFilmLinux.svg"


def test_the_font_ships_with_its_licence():
    assert (APP / "fonts" / "Righteous-Regular.ttf").read_bytes()[:4] == b"\x00\x01\x00\x00"
    licence = (APP / "fonts" / "Righteous-OFL.txt").read_text()
    assert "SIL OPEN FONT LICENSE Version 1.1" in licence
    assert "Reserved Font Name" in licence


def test_the_icon_in_the_app_is_the_packaged_icon():
    assert (APP / "icons" / ICON).read_bytes() == (
        ROOT / "packaging" / "flatpak" / ICON
    ).read_bytes()


def test_the_wheel_takes_the_whole_package_folder():
    # hatchling includes every file under a listed package unless something excludes it
    build = tomllib.loads((ROOT / "pyproject.toml").read_text())["tool"]["hatch"]["build"]
    assert build["targets"]["wheel"] == {"packages": ["src/opticfilm_linux"]}
    assert "exclude" not in build
