"""The draft page in site/ is self-contained and stays in step with the app."""

import re
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site"
APP = ROOT / "src" / "opticfilm_linux" / "app"
PAGE = (SITE / "index.html").read_text()
STYLE = (SITE / "style.css").read_text()


class Tags(HTMLParser):
    def __init__(self):
        super().__init__()
        self.found = []
        self.feed(PAGE)

    def handle_starttag(self, tag, attrs):
        self.found.append((tag, dict(attrs)))


TAGS = Tags().found


def test_nothing_is_loaded_from_another_host_and_there_is_no_script():
    loaded = [a["src"] for _, a in TAGS if "src" in a]
    loaded += [a["srcset"] for _, a in TAGS if "srcset" in a]
    loaded += [a["href"] for tag, a in TAGS if tag == "link"]
    loaded += re.findall(r'url\("([^"]+)"\)', STYLE)
    assert loaded and "@import" not in STYLE
    for path in loaded:
        assert ":" not in path and (SITE / path).is_file(), path
    assert not [tag for tag, _ in TAGS if tag in ("script", "iframe", "form")]


def test_links_inside_the_page_lead_somewhere():
    ids = {a["id"] for _, a in TAGS if "id" in a}
    targets = [a["href"] for tag, a in TAGS if tag == "a"]
    for target in targets:
        if target.startswith("#"):
            assert target[1:] in ids
        elif not target.startswith("https://"):
            assert (SITE / target).is_file()


def test_the_page_keeps_the_readme_warnings():
    text = " ".join(re.sub(r"<[^>]+>", "", PAGE).split())
    readme = " ".join((ROOT / "README.md").read_text().replace("> ", "").split())
    warning = (
        "Real scanning has worked on one unit, including 14 holders over two days at 3600 dpi; "
        "it has not been tested widely enough to call it reliable."
    )
    for claim in (warning, "Not affiliated with Plustek"):
        assert claim in text and claim in readme


def test_font_and_icon_copies_match_the_app():
    for name in ("Righteous-Regular.ttf", "Righteous-OFL.txt"):
        assert (SITE / "fonts" / name).read_bytes() == (APP / "fonts" / name).read_bytes()
    icon = APP / "icons" / "io.github.bearyjd.OpticFilmLinux.svg"
    assert (SITE / "images" / "icon.svg").read_bytes() == icon.read_bytes()
